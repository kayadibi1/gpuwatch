from __future__ import annotations

from pathlib import Path

import pytest

from gpuwatch.vendors._selectors import Selectors, load_selectors


def test_load_selectors_happy_path(tmp_path: Path) -> None:
    p = tmp_path / "selectors.yaml"
    p.write_text(
        "title: \"h1.product-title\"\n"
        "price: \".price .value\"\n"
        "availability: \".availability-status\"\n"
        "sold_by: \".sold-by\"\n"
        "breadcrumb: \".breadcrumb\"\n"
    )
    s = load_selectors(p)
    assert s.title == "h1.product-title"
    assert s.price == ".price .value"


def test_missing_required_field_raises(tmp_path: Path) -> None:
    p = tmp_path / "selectors.yaml"
    p.write_text("title: h1\n")
    with pytest.raises(ValueError):
        load_selectors(p)


def test_missing_file_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_selectors(tmp_path / "nope.yaml")
