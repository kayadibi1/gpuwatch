"""Instance + daemon manager.

Centralized tracking of every gpuwatch process on this machine:
  - The monitoring daemon (gpuwatch run)
  - The GUI server (gpuwatch gui)
  - Orphaned Chrome/Chromium subprocesses spawned by nodriver

Operations are idempotent: calling start() when something is running
returns the existing instance; calling stop() when nothing is running
is a no-op. PID files are self-healing (stale entries detected via
psutil).
"""
from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import psutil

DAEMON_PID_FILE = Path("data/gpuwatch-daemon.pid")
GUI_PID_FILE = Path("data/gpuwatch-gui.pid")
PID_FILE = DAEMON_PID_FILE  # backward-compat alias


@dataclass(frozen=True, slots=True)
class DaemonStatus:
    running: bool
    pid: int | None
    source: str   # "subprocess" | "external" | "none"


def _read_pid(path: Path = DAEMON_PID_FILE) -> int | None:
    if not path.exists():
        return None
    try:
        return int(path.read_text().strip())
    except Exception:
        return None


def _write_pid(pid: int, path: Path = DAEMON_PID_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(pid))


def _clear_pid(path: Path = DAEMON_PID_FILE) -> None:
    if path.exists():
        path.unlink()


def _proc_name(p: "psutil.Process") -> str:
    try:
        return (p.name() or "").lower()
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return ""


def _is_python(p: "psutil.Process") -> bool:
    # Only match the real python worker, not the uv wrapper that spawned
    # it. `uv run gpuwatch gui` has "gpuwatch gui" in ITS cmdline too, and
    # killing it would send SIGTERM to our own parent (exit code 15).
    name = _proc_name(p)
    return name.startswith("python") or name == "pythonw.exe"


def _is_gpuwatch_daemon(p: "psutil.Process") -> bool:
    if not _is_python(p):
        return False
    try:
        cmdline = " ".join(p.cmdline()).lower()
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False
    return "gpuwatch" in cmdline and " run" in cmdline and "gui" not in cmdline


def _is_gpuwatch_gui(p: "psutil.Process") -> bool:
    if not _is_python(p):
        return False
    try:
        cmdline = " ".join(p.cmdline()).lower()
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False
    return "gpuwatch" in cmdline and " gui" in cmdline


def _is_gpuwatch_process(p: "psutil.Process") -> bool:
    return _is_gpuwatch_daemon(p)


def _port_in_use(port: int) -> int | None:
    """Return PID holding the port, or None."""
    try:
        for c in psutil.net_connections(kind="tcp"):
            if c.laddr and c.laddr.port == port and c.status == "LISTEN":
                return c.pid
    except (psutil.AccessDenied, OSError):
        pass
    return None


def kill_process(pid: int, *, timeout: float = 5.0) -> bool:
    """Terminate a PID, force-kill if it doesn't exit. Returns True on success."""
    try:
        p = psutil.Process(pid)
        p.terminate()
        try:
            p.wait(timeout=timeout)
        except psutil.TimeoutExpired:
            p.kill()
        return True
    except psutil.NoSuchProcess:
        return True
    except psutil.AccessDenied:
        return False


def status() -> DaemonStatus:
    pid = _read_pid()
    if pid is not None and psutil.pid_exists(pid):
        try:
            p = psutil.Process(pid)
            if _is_gpuwatch_process(p):
                return DaemonStatus(running=True, pid=pid, source="subprocess")
        except psutil.NoSuchProcess:
            pass
    # Scan for any external gpuwatch run process (e.g., from Task Scheduler).
    for p in psutil.process_iter(["pid", "name"]):
        try:
            if _is_gpuwatch_process(p):
                return DaemonStatus(running=True, pid=p.pid, source="external")
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return DaemonStatus(running=False, pid=None, source="none")


def start() -> DaemonStatus:
    s = status()
    if s.running:
        return s
    # Spawn as detached process so it survives GUI being closed.
    creationflags = 0
    if sys.platform == "win32":
        creationflags = (
            subprocess.DETACHED_PROCESS
            | subprocess.CREATE_NEW_PROCESS_GROUP
            | subprocess.CREATE_NO_WINDOW
        )
    # Route stdout/stderr to a logfile so silent startup failures (missing
    # secret, bad config, import error) are visible — DEVNULL hid them.
    logs_dir = Path("logs")
    logs_dir.mkdir(parents=True, exist_ok=True)
    daemon_log = logs_dir / "daemon.log"
    log_fh = daemon_log.open("ab", buffering=0)
    try:
        proc = subprocess.Popen(
            [sys.executable, "-m", "gpuwatch", "run"],
            creationflags=creationflags,
            cwd=Path.cwd(),
            stdout=log_fh,
            stderr=log_fh,
        )
    finally:
        # Popen dup'd the fd; we can close ours.
        log_fh.close()
    _write_pid(proc.pid)

    # Verify the child is still alive after a short grace. If it exited
    # instantly (bad config, missing secret), report failure and surface
    # the last few log lines so the caller can display them.
    time.sleep(1.0)
    if proc.poll() is not None:
        _clear_pid()
        tail = ""
        try:
            raw = daemon_log.read_bytes()[-2000:]
            tail = raw.decode("utf-8", errors="replace").strip()
        except Exception:
            pass
        raise RuntimeError(
            f"daemon exited immediately (code {proc.returncode}). "
            f"Last log output:\n{tail or '(empty — check logs/daemon.log)'}"
        )
    return DaemonStatus(running=True, pid=proc.pid, source="subprocess")


def stop() -> DaemonStatus:
    s = status()
    if not s.running or s.pid is None:
        _clear_pid()
        return DaemonStatus(running=False, pid=None, source="none")
    kill_process(s.pid, timeout=10)
    _clear_pid()
    return DaemonStatus(running=False, pid=None, source="none")


# ── GUI server tracking ────────────────────────────────────────────────────

def _ancestor_pids() -> set[int]:
    """Walk up from self to collect ancestor PIDs.

    When launched via `uv run gpuwatch gui`, our parent (uv) and
    grandparent (cmd/explorer) aren't gpuwatch processes, but be safe
    anyway: never treat any ancestor as a gpuwatch GUI to kill.
    """
    out: set[int] = set()
    try:
        p: psutil.Process | None = psutil.Process(os.getpid())
    except psutil.NoSuchProcess:
        return out
    while p is not None:
        out.add(p.pid)
        try:
            p = p.parent()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            break
    return out


def gui_status() -> DaemonStatus:
    """Detect whether ANOTHER gpuwatch GUI server is running.

    Excludes the current process AND any ancestors so the GUI command
    doesn't kill its own uv/cmd parent during claim_gui_port().
    """
    excluded = _ancestor_pids()
    pid = _read_pid(GUI_PID_FILE)
    if pid is not None and pid not in excluded and psutil.pid_exists(pid):
        try:
            p = psutil.Process(pid)
            if _is_gpuwatch_gui(p):
                return DaemonStatus(running=True, pid=pid, source="subprocess")
        except psutil.NoSuchProcess:
            pass
    for p in psutil.process_iter(["pid"]):
        if p.pid in excluded:
            continue
        try:
            if _is_gpuwatch_gui(p):
                return DaemonStatus(running=True, pid=p.pid, source="external")
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return DaemonStatus(running=False, pid=None, source="none")


def claim_gui_port(port: int) -> int:
    """Prepare a port for our uvicorn bind; return the port actually claimed.

    Behavior:
      1. Kill any existing gpuwatch GUI (so repeat launches take over).
      2. If the requested port is now free → return it.
      3. If it's held by a gpuwatch/uvicorn/python process → kill + reuse.
      4. If held by anything else (WSL vmmem, Hyper-V, unrelated app) →
         fall back to the next free port in [port+1, port+20].
    """
    gs = gui_status()
    if gs.running and gs.pid is not None:
        kill_process(gs.pid, timeout=5)
        _clear_pid(GUI_PID_FILE)
        time.sleep(0.5)

    def _try(p: int) -> bool:
        """Can we bind p? True if free after any cleanup, else False."""
        holder = _port_in_use(p)
        if holder is None:
            return True
        try:
            proc = psutil.Process(holder)
            name = " ".join(proc.cmdline()).lower()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            name = ""
        if "gpuwatch" in name or "uvicorn" in name or ("python" in name and "gpuwatch" in name):
            kill_process(holder, timeout=5)
            time.sleep(0.5)
            return _port_in_use(p) is None
        return False

    if _try(port):
        return port
    # Requested port is held by something unrelated. Walk forward.
    for fallback in range(port + 1, port + 21):
        if _try(fallback):
            return fallback
    raise RuntimeError(
        f"ports {port}-{port + 20} are all held; free one or pass --port N"
    )


def register_gui_pid() -> None:
    _write_pid(os.getpid(), GUI_PID_FILE)


def unregister_gui_pid() -> None:
    _clear_pid(GUI_PID_FILE)


# ── Nuke everything ────────────────────────────────────────────────────────

def stop_all() -> dict[str, int]:
    """Kill daemon + GUI + any orphaned Playwright/nodriver Chrome. Returns
    counts of each kind of process killed."""
    killed = {"daemon": 0, "gui": 0, "chromium": 0}

    for p in psutil.process_iter(["pid"]):
        try:
            if _is_gpuwatch_daemon(p):
                kill_process(p.pid, timeout=5)
                killed["daemon"] += 1
            elif _is_gpuwatch_gui(p):
                # Don't kill ourselves if called from the GUI process.
                if p.pid != os.getpid():
                    kill_process(p.pid, timeout=5)
                    killed["gui"] += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    # Orphaned Chromium from Playwright's ms-playwright dir or our sessions/_nodriver.
    for p in psutil.process_iter(["pid", "name", "exe"]):
        try:
            name = (p.info.get("name") or "").lower()
            exe = (p.info.get("exe") or "").lower()
            if "chrome" in name or "chromium" in name:
                if "ms-playwright" in exe or "sessions\\_nodriver" in " ".join(p.cmdline()).lower():
                    kill_process(p.pid, timeout=3)
                    killed["chromium"] += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    _clear_pid(DAEMON_PID_FILE)
    _clear_pid(GUI_PID_FILE)
    return killed
