"""Deterministic rule-based agent core for the ALLO demo.

No LLM is called. The agent parses the customer message for an order
ID (ORD-1001 style), picks an intent from keywords, and calls one of
the MCP-style tools in tools.py. That is the point of the demo: the
data layer and the tools are real and tested, the language layer is
deliberately simple and replaceable.

To plug in a real LLM later, replace only parse_intent() with a call
that returns the same (intent, order_id, amount) tuple. The tools and
their validation do not change, so the correctness guarantees stay.
"""
import json
import re
from pathlib import Path

from .db import connect
from .tools import (
    ToolError,
    check_inventory,
    get_customer_orders,
    get_order_status,
    request_exchange,
    request_refund,
)

ORDER_RE = re.compile(r"ORD-\d+", re.IGNORECASE)
AMOUNT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:SAR|sar|r|riyals?)?")
SKU_RE = re.compile(r"[A-Z]{2,5}-[A-Z0-9-]+", re.IGNORECASE)


def parse_intent(text):
    """Return (intent, order_id, amount_sar) from a plain text message."""
    low = text.lower()
    match = ORDER_RE.search(text)
    order_id = match.group(0).upper() if match else None
    amount = None
    # Strip the order ID first, so ORD-1003 is never read as amount 1003.
    amount_match = AMOUNT_RE.search(ORDER_RE.sub("", text))
    if amount_match:
        amount = float(amount_match.group(1))
    if "refund" in low:
        intent = "refund"
    elif "exchange" in low or "replace" in low or "swap" in low:
        intent = "exchange"
    elif "stock" in low or "in stock" in low or "available" in low:
        intent = "inventory"
    elif "where" in low or "status" in low or "track" in low or order_id:
        intent = "order_status"
    elif "my orders" in low or "my order" in low or "list" in low:
        intent = "list_orders"
    else:
        intent = "unknown"
    return intent, order_id, amount


def answer(text, db_path):
    """Answer one customer message. Returns a plain text reply."""
    intent, order_id, amount = parse_intent(text)
    conn = connect(db_path)
    try:
        if intent == "order_status":
            if not order_id:
                return "Please share your order ID, for example ORD-1001, and I will check it."
            try:
                result = get_order_status(conn, order_id)
            except ToolError as exc:
                return "I could not find that order: %s" % exc
            items = ", ".join(
                "%s x%d" % (item["sku"], item["qty"]) for item in result["items"]
            )
            return (
                "Order %s is %s. Total %.2f SAR. Items: %s. "
                "Placed %s."
                % (
                    result["order_id"],
                    result["status"],
                    result["total_sar"],
                    items,
                    result["created_at"],
                )
            )
        if intent == "refund":
            if not order_id:
                return "Please share your order ID, for example ORD-1001, and the refund amount."
            if amount is None:
                return "Please share the refund amount in SAR for order %s." % order_id
            try:
                result = request_refund(conn, order_id, amount, "customer request")
            except ToolError as exc:
                return "Refund refused: %s" % exc
            return (
                "Refund approved for order %s, %.2f SAR. "
                "Refund ID %s."
                % (result["order_id"], result["amount_sar"], result["refund_id"])
            )
        if intent == "exchange":
            return (
                "To exchange an item, please use: "
                "python demo.py --exchange %s --old OLD-SKU --new NEW-SKU "
                "so I can check stock first." % (order_id or "ORD-1001")
            )
        if intent == "inventory":
            skus = SKU_RE.findall(text)
            sku = skus[0].upper() if skus else None
            if not sku:
                return "Please share a product code, for example TV-55-4K."
            try:
                result = check_inventory(conn, sku)
            except ToolError as exc:
                return "I could not check stock: %s" % exc
            return "%s (%s) has %d in stock, price %.2f SAR." % (
                result["sku"],
                result["name"],
                result["stock"],
                result["price_sar"],
            )
        if intent == "list_orders":
            return "Please share your customer ID, for example CUST-01, to list your orders."
        return (
            "I can help with order status, refunds, exchanges and stock checks. "
            "Try: where is my order ORD-1001?"
        )
    finally:
        conn.close()


def transcript_to_structured(text, db_path):
    """Turn one call transcript line into structured data.

    This is the ALLO mapping: every call becomes data. The function
    returns the parsed intent, order ID and amount, plus a timestamp.
    It never invents an order ID that is not in the text.
    """
    from .db import utc_now_iso

    intent, order_id, amount = parse_intent(text)
    return {
        "transcript": text,
        "intent": intent,
        "order_id": order_id,
        "amount_sar": amount,
        "recorded_at": utc_now_iso(),
    }


def export_transcript(text, db_path, export_path):
    """Answer one message and append one structured record to a JSONL file.

    Each line has intent, order_id, amount_sar, recorded_at in UTC Z,
    and the outcome, the plain text reply the caller got. Appending, so
    one file holds the whole call history in order. The transcript
    itself is parsed first, then answer() runs once, so a refund is
    never applied twice.
    """
    structured = transcript_to_structured(text, db_path)
    reply = answer(text, db_path)
    record = {**structured, "outcome": reply}
    path = Path(export_path)
    if str(path.parent) not in ("", "."):
        path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")
    return record
