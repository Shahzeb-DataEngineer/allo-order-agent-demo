# ALLO demo: the data layer behind a retail AI agent

A small, local Python demo by Shahzeb Ali. It shows the reliable data
layer and MCP-style tools behind an AI agent for a Saudi retailer:
order status, re-orders, refunds, exchanges and stock checks.

Try the live demo: https://shahzeb-dataengineer.github.io/allo-order-agent-demo/

## Screenshots

![Live demo](docs/screenshots/live-demo.png)

The live browser demo: order lookup, ask the agent, refunds and
exchanges, all in the browser with no install.

![Order lookup](docs/screenshots/order-lookup.png)

Order lookup by ID and in plain text, answered from the database.

![Refund and FAQ](docs/screenshots/refund-faq.png)

An approved refund and a help article lookup, with no guessing.

![Tests passing](docs/screenshots/tests-pass.png)

The full test suite passing, 32 tests.

## What ALLO problem this maps to

ALLO builds Arabic-first AI voice agents for Saudi retailers. Every
call becomes data: transcripts, outcomes, minutes billed. That data
must be exactly right, or the agent will discount, promise or refund
the wrong thing.

This demo covers the backend side of that promise:

- Order status: a caller asks where order ORD-1001 is, the agent
  looks it up and answers from the database, never from memory.
- Refunds: a caller asks for a refund, the agent validates the order,
  the status and the amount before approving anything. Refunds and
  exchanges are only allowed within 14 days of the order date.
- Exchanges: a caller asks to swap an item, the agent checks stock
  for the new item first, then swaps it and updates inventory.
- Add-ons and re-orders: the same tools, get_order_status and
  check_inventory, are what a re-order or add-on flow would call.
- Transcripts to structured data: one call line becomes one
  structured record with intent, order ID and amount, plus a
  timestamp. See `python demo.py --structured "..."`. With
  `python demo.py --ask "..." --export transcript.jsonl` the record
  is appended to a JSONL file, one line per call, with the outcome
  included, so the whole call history is kept in order.
- Help articles: a caller asks a policy question, the agent
  searches a local FAQ first instead of guessing. See
  `python demo.py --faq "how do I return a TV?"`. No LLM and no
  network, the lookup is keyword scoring over 12 local articles.
- Store webhooks: Salla or Zid sends an order or stock update and
  the demo applies it only after checking it. See
  `python demo.py --webhook webhook.json`. A bad event changes
  nothing and says why.

## Architecture, in text

```
Caller (text in this demo, voice in real life)
  -> agent.py, deterministic rule-based core, no LLM
    -> tools.py, MCP-style tool registry, 6 tools
      -> db.py, SQLite store, audit log on every write
        -> demo.db, customers, products, orders, refunds, exchanges
  -> faq.py, local help articles, keyword search, no LLM
  -> webhook.py, Salla and Zid order and stock updates
```

The agent core is deliberately simple. It parses an order ID and a
keyword, then calls a tool. To plug in a real LLM later, replace only
`parse_intent()` in `agent.py` with a call that returns the same
(intent, order_id, amount) tuple. The tools and their validation do
not change.

The tools are plain Python functions with a name and a description,
registered in `TOOL_REGISTRY` in `tools.py`. That is the same shape
an MCP server exposes. Wrapping each registry entry as an MCP tool
is a small step, and the validation logic stays unchanged.

## Correctness rules

These are the point of the demo, and they match Shahzeb's delta-rs
work on silent data corruption:

1. Every refund and exchange validates first: order must exist,
   status must allow it, amount must not exceed the order total,
   the new item must be in stock.
2. A double refund is refused. A partial refund is allowed, but the
   total refunded for one order can never exceed the order total.
3. Every approved refund or exchange writes one audit log row, so
   no state change is ever silent.
4. A failed tool call changes nothing and says why, in plain words.
5. Refunds and exchanges are only allowed within 14 days of the order
   date. After 14 days the tool refuses with a clear message and
   writes nothing.
6. Every timestamp is timezone-aware UTC, stored as ISO8601 with Z,
   for example 2026-11-20T10:00:00Z. This follows the same rule as
   delta-rs PR 4866, which wrote TIMESTAMP partition values with an
   explicit UTC offset. No naive datetimes, no local time.
7. A webhook event is checked first: source must be salla or zid,
   the order or SKU must exist, and the new status or stock must
   be valid. A bad event writes nothing. An accepted event writes
   one audit log row. The FAQ lookup never touches the orders
   database and never invents an order ID.

## How to run

Python 3.11 or newer. No paid APIs, no network, no LLM calls.

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python demo.py --init
.venv/bin/python demo.py --order ORD-1001
.venv/bin/python demo.py --ask "where is my order ORD-1001?"
.venv/bin/python demo.py --ask "where is my order ORD-1001?" --export transcript.jsonl
.venv/bin/python demo.py --refund ORD-1001 --amount 2199 --reason "TV faulty"
.venv/bin/python demo.py --exchange ORD-1008 --old ABAYA-NVY-L --new ABAYA-BLK-M --reason "wrong size"
.venv/bin/python demo.py --customer CUST-01
.venv/bin/python demo.py --tools
.venv/bin/python demo.py --faq "how do I return a TV?"
.venv/bin/python demo.py --webhook webhook.json
```

To run the tests:

```
.venv/bin/python -m pytest -v
```

## Seed data

10 customers, 8 products, 14 orders, all in a Saudi retail context,
prices in SAR, dates in November 2026. Order IDs run ORD-1001 to
ORD-1014. One product, ABAYA-NVY-L, starts at 0 stock on purpose,
so the out of stock exchange path can be shown.

## Files

- `demo.py`: CLI entry point.
- `allo_demo/db.py`: SQLite schema, seed data, UTC timestamp helpers.
- `allo_demo/tools.py`: MCP-style tool registry, 6 tools, all validation.
- `allo_demo/agent.py`: deterministic agent core and transcript parser.
- `allo_demo/faq.py`: local help articles and keyword search, no LLM.
- `allo_demo/webhook.py`: Salla and Zid order and stock updates.
- `tests/test_demo.py`: 21 tests, including order not found, refund
  amount mismatch, double refund prevention, exchange out of stock,
  transcript export to JSONL, the 14-day refund and exchange window
  and timezone format.
- `tests/test_faq.py`: 6 tests for the FAQ lookup, including no
  match and never inventing an order ID.
- `tests/test_webhook.py`: 5 tests for the webhook, including
  invalid source, unknown order and bad payloads that change
  nothing.

## Honest scope note

This is a deterministic demo, built locally in about a day of work.
It has no live voice, no real Shopify or Salla integration, no real
LLM calls by default, and no connection to ALLO. ALLO has not used
it, asked for it or seen it. It is a portfolio demo to show the data
layer and tool design, not a production system.
