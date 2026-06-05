"""TLS certificate fingerprint pins per vendor domain.

Populated with real SHA-256 fingerprints in Phase 2 (per-vendor). In Phase
1 this module exposes the data structure and pinning helper; the pin map
starts empty, so `require_pin()` is a no-op unless a pin is present.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class TlsPin:
    host: str
    sha256_fingerprints: tuple[str, ...]


# Populated in Phase 2; empty in Phase 1.
PINS: dict[str, TlsPin] = {}


def require_pin(host: str, presented_fingerprint: str) -> None:
    """Raise ValueError if `host` has a pin and the presented cert doesn't match."""
    pin = PINS.get(host)
    if pin is None:
        return
    if presented_fingerprint.lower() not in {p.lower() for p in pin.sha256_fingerprints}:
        raise ValueError(
            f"TLS pin mismatch for {host}: saw {presented_fingerprint}, "
            f"expected one of {pin.sha256_fingerprints}"
        )
