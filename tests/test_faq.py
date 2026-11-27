"""Tests for the FAQ lookup. Run: python -m pytest -v"""
from allo_demo.faq import DOCS, search_faq


# FAQ lookup

def test_faq_exact_match():
    results = search_faq("how do I return a TV?")
    assert len(results) >= 1
    assert results[0]["id"] == "returns-window"
    assert results[0]["score"] > 0
    assert "14 days" in results[0]["text"]


def test_faq_partial_match():
    # Only the word refund is present, so a refund article still wins.
    results = search_faq("refund time")
    assert len(results) >= 1
    assert results[0]["id"] in ("refund-timing", "refund-amount")
    assert "refund" in results[0]["text"].lower()


def test_faq_no_match_returns_empty():
    results = search_faq("what is the weather in Paris?")
    assert results == []


def test_faq_never_invents_order_id():
    results = search_faq("where is my order ORD-9999?")
    # The lookup returns help articles only, never order data.
    for item in results:
        assert "order_id" not in item
        assert "ORD-" not in item["title"]
        assert "ORD-" not in item["text"]
    # And an empty query also returns nothing, never a guessed order.
    assert search_faq("") == []
    assert search_faq("   ") == []


def test_faq_knowledge_base_has_twelve_docs():
    assert len(DOCS) == 12
    ids = {doc["id"] for doc in DOCS}
    assert "returns-window" in ids
    assert "salla-orders" in ids
    assert "zid-orders" in ids


def test_faq_tool_is_registered():
    from allo_demo.tools import TOOL_REGISTRY

    assert "search_faq" in TOOL_REGISTRY
    assert len(TOOL_REGISTRY) == 6
