"""Offline exact chat scope and manifest regression tests for the pricing catalog."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import pricing_catalog as pc

HOST = "inference.a-11-oy.com"
CHAT = "/v1/chat/completions"
EXPRESSION = (
    '(http.host eq "inference.a-11-oy.com" and http.request.method eq "POST" '
    'and http.request.uri.path eq "/v1/chat/completions" and http.request.uri.query eq "")'
)


@pytest.fixture
def exact():
    """Change only the route in memory, preserving rule, amount and recipient."""
    catalog = pc.load_catalog()
    snapshot = json.loads((pc.ROOT / catalog["sources"]["rules_export"]).read_text(encoding="utf-8"))
    entry, = catalog["charged"]
    entry.pop("path_prefixes", None)
    entry.update(path_exact=CHAT, query_empty=True, expression=EXPRESSION, surface="chat")
    rules = snapshot[entry["zone"]]["result"]["rules"]
    rule = next(row for row in rules if row["id"] == entry["rule_id"])
    rule["expression"] = EXPRESSION
    return catalog, snapshot, entry, rule


def test_exact_rule_and_generated_outputs(exact):
    catalog, snapshot, entry, _ = exact
    pc.validate_catalog(catalog)
    assert pc.check(catalog, snapshot, None) == []
    outputs = pc.render_all(catalog, "a" * 64)
    manifest = json.loads(outputs["x402-pricing.json"])
    row, = manifest["paid_surfaces"]
    assert row["path_exact"] == CHAT and row["query_empty"] is True
    assert "path_prefixes" not in row
    assert row["host"] == HOST and row["methods"] == ["POST"]
    assert row["amount_atomic"] == "20000" and row["rule_id"] == entry["rule_id"]
    assert manifest["payment"]["pay_to"] == catalog["payment"]["pay_to"]
    for name in ("per-call-table.html", "per-call-table.md"):
        assert CHAT in outputs[name] and "exact path, empty query" in outputs[name]
        assert "Path prefix" not in outputs[name]


def test_chat_request_matrix():
    tree = pc.parse_expression(EXPRESSION)
    paths = (CHAT, CHAT + "/", CHAT + "x", CHAT + "/stream", CHAT + "?a=1", CHAT + "?flag",
             CHAT.upper(), CHAT + "%3Fflag", "/v1/completions", "/v1/responses")
    for host in (HOST, "api.a-11-oy.com", "a-11-oy.com"):
        for method in pc.HTTP_METHODS:
            for path in paths:
                req = dict(pc._request(f"https://{host}{path}", False), method=method)
                assert pc.evaluate(tree, req) is (host == HOST and method == "POST" and path == CHAT)
    query = pc._request(f"https://{HOST}{CHAT}?a=1", False)
    assert query["path"] == CHAT and query["query"] == "a=1"


@pytest.mark.parametrize("bad", [False, 1, "true", None])
def test_query_requirement_is_strict(exact, bad):
    catalog, snapshot, entry, _ = exact
    entry["query_empty"] = bad
    with pytest.raises(pc.CatalogError):
        pc.validate_catalog(catalog)
    assert pc.check(catalog, snapshot, None)


@pytest.mark.parametrize("change", ["missing-query", "missing-path", "mixed", "prefix-only"])
def test_no_implicit_prefix_fallback(exact, change):
    catalog, snapshot, entry, _ = exact
    if change in ("missing-query", "prefix-only"):
        del entry["query_empty"]
    if change in ("missing-path", "prefix-only"):
        del entry["path_exact"]
    if change in ("mixed", "prefix-only"):
        entry["path_prefixes"] = [CHAT]
    with pytest.raises(pc.CatalogError):
        pc.validate_catalog(catalog)
    assert pc.check(catalog, snapshot, None)


@pytest.mark.parametrize("expression", [
    EXPRESSION.replace(' and http.request.uri.query eq ""', ""),
    EXPRESSION.replace('query eq ""', 'query ne ""'),
    EXPRESSION.replace('query eq ""', 'query eq "a=1"'),
    EXPRESSION.replace('path eq "/v1/chat/completions"', 'path eq "/v1/responses"'),
    EXPRESSION.replace('http.request.uri.path eq "/v1/chat/completions"',
                       'starts_with(http.request.uri.path, "/v1/chat/completions")'),
    EXPRESSION.replace('"POST"', '"GET"'),
    EXPRESSION.replace(HOST, "api.a-11-oy.com"),
])
def test_drift_detected_even_when_both_expression_copies_change(exact, expression):
    catalog, snapshot, entry, rule = exact
    entry["expression"] = rule["expression"] = expression
    with pytest.raises(pc.CatalogError):
        pc.validate_catalog(catalog)
    assert pc.check(catalog, snapshot, None)


def test_historical_prefix_output():
    path = pc.ROOT / "pricing/snapshots/catalog-2026-11-13.yaml"
    catalog = pc.load_catalog(path)
    rows = pc.build_manifest(catalog, pc.catalog_digest(path))["paid_surfaces"]
    assert rows and all("path_prefixes" in row and "path_exact" not in row
                        and "query_empty" not in row for row in rows)
