#!/usr/bin/env python3
"""CLI for the ALLO demo.

Examples:
  python demo.py --order ORD-1001
  python demo.py --ask "where is my order ORD-1001?"
  python demo.py --ask "refund 2199 for order ORD-1001"
  python demo.py --refund ORD-1001 --amount 2199 --reason "TV faulty"
  python demo.py --exchange ORD-1008 --old ABAYA-NVY-L --new ABAYA-BLK-M --reason "wrong size"
  python demo.py --customer CUST-01
  python demo.py --tools

The demo uses a local SQLite file, demo.db. Run --init to rebuild it
from the seed data. No network, no paid APIs, no LLM calls.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from allo_demo.agent import answer, export_transcript, transcript_to_structured
from allo_demo.db import connect, init_db
from allo_demo.tools import (
    ToolError,
    get_customer_orders,
    get_order_status,
    list_tools,
    request_exchange,
    request_refund,
    search_faq,
)
from allo_demo.webhook import handle_webhook

DB_PATH = Path(__file__).parent / "demo.db"


def main():
    parser = argparse.ArgumentParser(description="ALLO demo: order status, refunds and exchanges")
    parser.add_argument("--init", action="store_true", help="rebuild demo.db from seed data")
    parser.add_argument("--order", help="show one order, e.g. ORD-1001")
    parser.add_argument("--ask", help="ask in plain text, e.g. where is my order ORD-1001?")
    parser.add_argument("--customer", help="list orders for a customer, e.g. CUST-01")
    parser.add_argument("--refund", help="order ID to refund, use with --amount")
    parser.add_argument("--amount", type=float, help="refund amount in SAR")
    parser.add_argument("--reason", default="customer request", help="reason for refund or exchange")
    parser.add_argument("--exchange", help="order ID to exchange, use with --old and --new")
    parser.add_argument("--old", help="old SKU for an exchange")
    parser.add_argument("--new", help="new SKU for an exchange")
    parser.add_argument("--tools", action="store_true", help="list the MCP-style tools")
    parser.add_argument("--faq", help="search help articles, e.g. how do I return a TV?")
    parser.add_argument("--webhook", help="apply a Salla or Zid webhook JSON file, e.g. webhook.json")
    parser.add_argument("--structured", help="turn one transcript line into structured data")
    parser.add_argument("--export", help="with --ask, append the structured record to this JSONL file")
    args = parser.parse_args()

    if args.init:
        if DB_PATH.exists():
            DB_PATH.unlink()
        init_db(DB_PATH)
        print("Database rebuilt: %s (10 customers, 14 orders)" % DB_PATH.name)
        return 0

    if not DB_PATH.exists():
        init_db(DB_PATH)

    if args.tools:
        for item in list_tools():
            print("%s: %s" % (item["name"], item["description"]))
        return 0

    if args.order:
        conn = connect(DB_PATH)
        try:
            result = get_order_status(conn, args.order.upper())
        except ToolError as exc:
            print("Error: %s" % exc)
            return 1
        finally:
            conn.close()
        print(json.dumps(result, indent=2))
        return 0

    if args.faq:
        conn = connect(DB_PATH)
        try:
            results = search_faq(conn, args.faq)
        finally:
            conn.close()
        if not results:
            print("No matching help article found for: %s" % args.faq)
            return 0
        for item in results:
            print("[%s] %s (score %d)" % (item["id"], item["title"], item["score"]))
            print(item["text"])
            print()
        return 0

    if args.webhook:
        try:
            with open(args.webhook, encoding="utf-8") as handle:
                event = json.load(handle)
        except FileNotFoundError:
            print("Error: webhook file not found: %s" % args.webhook)
            return 2
        except json.JSONDecodeError as exc:
            print("Error: webhook file is not valid JSON: %s" % exc)
            return 2
        conn = connect(DB_PATH)
        try:
            result = handle_webhook(conn, event)
        except ToolError as exc:
            print("Webhook refused: %s" % exc)
            return 1
        finally:
            conn.close()
        print(json.dumps(result, indent=2))
        return 0

    if args.ask:
        if args.export:
            record = export_transcript(args.ask, DB_PATH, args.export)
            print(record["outcome"])
        else:
            print(answer(args.ask, DB_PATH))
        return 0

    if args.structured:
        print(json.dumps(transcript_to_structured(args.structured, DB_PATH), indent=2))
        return 0

    if args.customer:
        conn = connect(DB_PATH)
        try:
            result = get_customer_orders(conn, args.customer.upper())
        except ToolError as exc:
            print("Error: %s" % exc)
            return 1
        finally:
            conn.close()
        customer = result["customer"]
        print("Customer %s, %s, %s" % (customer["customer_id"], customer["name"], customer["city"]))
        for order in result["orders"]:
            print("  %s  %-11s  %.2f SAR  %s" % (
                order["order_id"], order["status"], order["total_sar"], order["created_at"]))
        return 0

    if args.refund:
        if args.amount is None:
            print("Error: --refund needs --amount in SAR")
            return 2
        conn = connect(DB_PATH)
        try:
            result = request_refund(conn, args.refund.upper(), args.amount, args.reason)
        except ToolError as exc:
            print("Refund refused: %s" % exc)
            return 1
        finally:
            conn.close()
        print("Refund approved: %s for order %s, %.2f SAR" % (
            result["refund_id"], result["order_id"], result["amount_sar"]))
        return 0

    if args.exchange:
        if not args.old or not args.new:
            print("Error: --exchange needs --old and --new SKU")
            return 2
        conn = connect(DB_PATH)
        try:
            result = request_exchange(
                conn, args.exchange.upper(), args.old.upper(), args.new.upper(), args.reason
            )
        except ToolError as exc:
            print("Exchange refused: %s" % exc)
            return 1
        finally:
            conn.close()
        print("Exchange approved: %s for order %s, %s to %s" % (
            result["exchange_id"], result["order_id"], result["old_sku"], result["new_sku"]))
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
