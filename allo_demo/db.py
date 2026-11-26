"""SQLite store for the ALLO demo.

Correctness rule, borrowed from Shahzeb's delta-rs PR 4866 work:
every timestamp is timezone-aware UTC and stored as ISO8601 with a
trailing Z, for example 2026-11-20T10:00:00Z. No naive datetimes, no
local time, no ambiguous offset. The helper utc_now_iso() is the only
way the code creates a timestamp.
"""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def utc_now_iso():
    """Return the current time as ISO8601 UTC with Z, e.g. 2026-11-26T12:00:00Z."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def format_ts(dt):
    """Format an aware datetime as ISO8601 UTC with Z."""
    if dt.tzinfo is None:
        raise ValueError("naive datetime refused: timestamps must be timezone-aware UTC")
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(value):
    """Parse an ISO8601 Z timestamp back to an aware datetime."""
    if not value.endswith("Z"):
        raise ValueError("timestamp must end with Z: %r" % value)
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


SCHEMA = """
CREATE TABLE IF NOT EXISTS customers (
    customer_id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    phone TEXT NOT NULL,
    city TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS products (
    sku TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    price_sar REAL NOT NULL,
    category TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS inventory (
    sku TEXT PRIMARY KEY REFERENCES products(sku),
    stock INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers(customer_id),
    status TEXT NOT NULL,
    total_sar REAL NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id TEXT NOT NULL REFERENCES orders(order_id),
    sku TEXT NOT NULL REFERENCES products(sku),
    qty INTEGER NOT NULL,
    price_sar REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS refunds (
    refund_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL REFERENCES orders(order_id),
    amount_sar REAL NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exchanges (
    exchange_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL REFERENCES orders(order_id),
    old_sku TEXT NOT NULL,
    new_sku TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    order_id TEXT,
    details TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""

CUSTOMERS = [
    ("CUST-01", "Sara Alotaibi", "+966501234567", "Riyadh"),
    ("CUST-02", "Mohammed Alharbi", "+966502345678", "Jeddah"),
    ("CUST-03", "Noura Alqahtani", "+966503456789", "Riyadh"),
    ("CUST-04", "Khalid Aldossary", "+966504567890", "Dammam"),
    ("CUST-05", "Layla Alrashid", "+966505678901", "Riyadh"),
    ("CUST-06", "Fahad Almutairi", "+966506789012", "Makkah"),
    ("CUST-07", "Reem Alshehri", "+966507890123", "Jeddah"),
    ("CUST-08", "Omar Alsubaie", "+966508901234", "Riyadh"),
    ("CUST-09", "Huda Alghamdi", "+966509012345", "Khobar"),
    ("CUST-10", "Turki Alsaud", "+966500123456", "Riyadh"),
]

PRODUCTS = [
    ("TV-55-4K", "Samsung 55 inch 4K TV", 2199.00, "Electronics"),
    ("TV-43-4K", "Samsung 43 inch 4K TV", 1499.00, "Electronics"),
    ("PHONE-A55", "Samsung Galaxy A55", 1599.00, "Electronics"),
    ("ABAYA-BLK-M", "Black Abaya, size M", 349.00, "Fashion"),
    ("ABAYA-NVY-L", "Navy Abaya, size L", 379.00, "Fashion"),
    ("PERF-OUD-100", "Oud Perfume 100ml", 459.00, "Beauty"),
    ("SHOE-RUN-42", "Running Shoes, size 42", 549.00, "Fashion"),
    ("COFFEE-ARAB", "Arabic Coffee Set", 189.00, "Home"),
]

INVENTORY = [
    ("TV-55-4K", 12),
    ("TV-43-4K", 8),
    ("PHONE-A55", 25),
    ("ABAYA-BLK-M", 30),
    ("ABAYA-NVY-L", 0),
    ("PERF-OUD-100", 18),
    ("SHOE-RUN-42", 5),
    ("COFFEE-ARAB", 40),
]

# (order_id, customer_id, status, total, created_at)
ORDERS = [
    ("ORD-1001", "CUST-01", "delivered", 2199.00, "2026-11-10T10:00:00Z"),
    ("ORD-1002", "CUST-01", "shipped", 349.00, "2026-11-18T14:30:00Z"),
    ("ORD-1003", "CUST-02", "delivered", 1599.00, "2026-11-08T09:15:00Z"),
    ("ORD-1004", "CUST-03", "delivered", 459.00, "2026-11-12T16:45:00Z"),
    ("ORD-1005", "CUST-03", "processing", 549.00, "2026-11-20T11:00:00Z"),
    ("ORD-1006", "CUST-04", "delivered", 1499.00, "2026-11-05T08:20:00Z"),
    ("ORD-1007", "CUST-05", "cancelled", 189.00, "2026-11-15T13:10:00Z"),
    ("ORD-1008", "CUST-05", "delivered", 379.00, "2026-11-09T17:25:00Z"),
    ("ORD-1009", "CUST-06", "shipped", 2199.00, "2026-11-19T09:40:00Z"),
    ("ORD-1010", "CUST-07", "delivered", 349.00, "2026-11-11T12:05:00Z"),
    ("ORD-1011", "CUST-07", "processing", 1599.00, "2026-11-21T15:50:00Z"),
    ("ORD-1012", "CUST-08", "delivered", 459.00, "2026-11-07T10:35:00Z"),
    ("ORD-1013", "CUST-09", "delivered", 549.00, "2026-11-13T18:00:00Z"),
    ("ORD-1014", "CUST-10", "shipped", 189.00, "2026-11-22T09:00:00Z"),
]

ORDER_ITEMS = [
    ("ORD-1001", "TV-55-4K", 1, 2199.00),
    ("ORD-1002", "ABAYA-BLK-M", 1, 349.00),
    ("ORD-1003", "PHONE-A55", 1, 1599.00),
    ("ORD-1004", "PERF-OUD-100", 1, 459.00),
    ("ORD-1005", "SHOE-RUN-42", 1, 549.00),
    ("ORD-1006", "TV-43-4K", 1, 1499.00),
    ("ORD-1007", "COFFEE-ARAB", 1, 189.00),
    ("ORD-1008", "ABAYA-NVY-L", 1, 379.00),
    ("ORD-1009", "TV-55-4K", 1, 2199.00),
    ("ORD-1010", "ABAYA-BLK-M", 1, 349.00),
    ("ORD-1011", "PHONE-A55", 1, 1599.00),
    ("ORD-1012", "PERF-OUD-100", 1, 459.00),
    ("ORD-1013", "SHOE-RUN-42", 1, 549.00),
    ("ORD-1014", "COFFEE-ARAB", 1, 189.00),
]


def connect(db_path):
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path):
    """Create schema and seed data. Idempotent: existing tables are kept."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        conn.executescript(SCHEMA)
        count = conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0]
        if count == 0:
            conn.executemany(
                "INSERT INTO customers VALUES (?, ?, ?, ?)", CUSTOMERS
            )
            conn.executemany(
                "INSERT INTO products VALUES (?, ?, ?, ?)", PRODUCTS
            )
            seed_time = "2026-11-01T00:00:00Z"
            conn.executemany(
                "INSERT INTO inventory VALUES (?, ?, ?)",
                [(sku, stock, seed_time) for sku, stock in INVENTORY],
            )
            for order_id, cust, status, total, created in ORDERS:
                conn.execute(
                    "INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?)",
                    (order_id, cust, status, total, created, created),
                )
            conn.executemany(
                "INSERT INTO order_items (order_id, sku, qty, price_sar) VALUES (?, ?, ?, ?)",
                ORDER_ITEMS,
            )
            conn.execute(
                "INSERT INTO audit_log (action, order_id, details, created_at) VALUES (?, ?, ?, ?)",
                ("seed", None, json.dumps({"customers": 10, "orders": 14}), seed_time),
            )
        conn.commit()
    finally:
        conn.close()
    return path


def get_order(conn, order_id):
    row = conn.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    if row is None:
        return None
    items = conn.execute(
        "SELECT sku, qty, price_sar FROM order_items WHERE order_id = ?",
        (order_id,),
    ).fetchall()
    return {"order": dict(row), "items": [dict(r) for r in items]}


def log_audit(conn, action, order_id, details):
    conn.execute(
        "INSERT INTO audit_log (action, order_id, details, created_at) VALUES (?, ?, ?, ?)",
        (action, order_id, json.dumps(details), utc_now_iso()),
    )
