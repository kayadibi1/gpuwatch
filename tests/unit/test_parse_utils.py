from __future__ import annotations

from gpuwatch.vendors._parse import (
    extract_jsonld_product,
    parse_price_to_cents,
    select_text,
)


def test_extract_jsonld_product_single_script() -> None:
    html = """
    <html><head>
    <script type="application/ld+json">
    {
      "@context": "https://schema.org",
      "@type": "Product",
      "name": "NVIDIA RTX 5090 FE",
      "offers": {
        "@type": "Offer",
        "price": "1999.00",
        "priceCurrency": "USD",
        "itemCondition": "https://schema.org/NewCondition",
        "availability": "https://schema.org/InStock",
        "seller": {"@type": "Organization", "name": "Best Buy"}
      }
    }
    </script></head><body></body></html>
    """
    p = extract_jsonld_product(html)
    assert p is not None
    assert p["name"] == "NVIDIA RTX 5090 FE"
    assert p["offers"]["price"] == "1999.00"


def test_extract_jsonld_ignores_non_product() -> None:
    html = """
    <script type="application/ld+json">
    {"@type": "Organization", "name": "Best Buy"}
    </script>
    <script type="application/ld+json">
    {"@type": "Product", "name": "X", "offers": {"price": "10", "priceCurrency": "USD"}}
    </script>
    """
    p = extract_jsonld_product(html)
    assert p is not None
    assert p["name"] == "X"


def test_extract_jsonld_returns_none_when_absent() -> None:
    assert extract_jsonld_product("<html><body>no script</body></html>") is None


def test_extract_jsonld_handles_malformed_gracefully() -> None:
    html = """
    <script type="application/ld+json">{not valid json</script>
    <script type="application/ld+json">{"@type":"Product","name":"X","offers":{"price":"1","priceCurrency":"USD"}}</script>
    """
    p = extract_jsonld_product(html)
    assert p is not None
    assert p["name"] == "X"


def test_extract_jsonld_handles_graph_wrapper() -> None:
    """Some sites wrap things in @graph."""
    html = """
    <script type="application/ld+json">
    {"@context":"https://schema.org","@graph":[
      {"@type":"Organization","name":"x"},
      {"@type":"Product","name":"5090","offers":{"price":"1","priceCurrency":"USD"}}
    ]}
    </script>
    """
    p = extract_jsonld_product(html)
    assert p is not None
    assert p["name"] == "5090"


def test_parse_price_to_cents_happy() -> None:
    assert parse_price_to_cents("1999.00") == 199_900
    assert parse_price_to_cents("$2,799.99") == 279_999
    assert parse_price_to_cents("1,999") == 199_900
    assert parse_price_to_cents("2799") == 279_900


def test_parse_price_to_cents_fail_closed() -> None:
    assert parse_price_to_cents("") is None
    assert parse_price_to_cents("TBD") is None
    assert parse_price_to_cents("see cart") is None
    assert parse_price_to_cents(None) is None
    # Catch the classic "$" glitch — a malformed value must not parse to 0 or pass.
    assert parse_price_to_cents("$") is None
    assert parse_price_to_cents("$.") is None


def test_select_text_returns_none_when_missing() -> None:
    html = "<html><body><div class='x'>hi</div></body></html>"
    assert select_text(html, ".y") is None
    assert select_text(html, ".x") == "hi"
