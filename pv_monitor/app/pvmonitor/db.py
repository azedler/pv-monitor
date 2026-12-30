"""SQLite storage. Only captured values live here; nothing derived is stored."""

from __future__ import annotations

import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS investments (
    id INTEGER PRIMARY KEY,
    date TEXT,
    quantity REAL,
    label TEXT NOT NULL,
    amount REAL NOT NULL,
    category TEXT
);
CREATE TABLE IF NOT EXISTS tariffs (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('grid', 'heat', 'feed_in')),
    valid_from TEXT NOT NULL,
    starts_on TEXT,
    energy_price REAL NOT NULL,
    base_price_year REAL,
    provider TEXT,
    note TEXT,
    contract_end TEXT,
    price_guarantee_until TEXT,
    monthly_payment REAL,
    rate_to_10 REAL,
    rate_10_40 REAL
);
CREATE TABLE IF NOT EXISTS meters (
    id INTEGER PRIMARY KEY,
    label TEXT NOT NULL,
    number TEXT,
    kind TEXT NOT NULL CHECK (kind IN ('grid', 'heat', 'feed_in')),
    active_from TEXT,
    active_to TEXT
);
CREATE TABLE IF NOT EXISTS readings (
    id INTEGER PRIMARY KEY,
    meter_id INTEGER NOT NULL REFERENCES meters(id) ON DELETE CASCADE,
    month TEXT NOT NULL,
    date TEXT,
    value REAL NOT NULL,
    source TEXT NOT NULL DEFAULT 'manual',
    photo TEXT,
    UNIQUE (meter_id, month)
);
CREATE TABLE IF NOT EXISTS monthly_values (
    month TEXT PRIMARY KEY,
    reading_date TEXT,
    pv_yield REAL,
    battery_charged REAL,
    battery_discharged REAL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""

INVESTMENT_FIELDS = ("date", "quantity", "label", "amount", "category")
TARIFF_FIELDS = (
    "kind",
    "valid_from",
    "starts_on",
    "energy_price",
    "base_price_year",
    "provider",
    "note",
    "contract_end",
    "price_guarantee_until",
    "monthly_payment",
    "rate_to_10",
    "rate_10_40",
)
READING_KINDS = {"grid": "grid_reading", "feed_in": "feed_reading", "heat": "heat_reading"}
MONTH_VALUE_FIELDS = ("reading_date", "pv_yield", "battery_charged", "battery_discharged", "hut_yield")
DEFAULT_METERS = (("Hausstrom", "grid"), ("Einspeisung", "feed_in"))


def connect(path: str) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.executescript(SCHEMA)
    _migrate(con)
    return con


# columns added after the first release: (table, column, type)
ADDED_COLUMNS = (
    ("tariffs", "monthly_payment", "REAL"),
    ("tariffs", "rate_to_10", "REAL"),
    ("tariffs", "rate_10_40", "REAL"),
    ("monthly_values", "hut_yield", "REAL"),
)


STALE_NOTES = ("Einspeisevergütung, aus der Excel übernommen", "Wärmestrom, aus der Excel übernommen")


def _migrate(con):
    """Bring a database created by an older version up to the schema."""
    for table, column, kind in ADDED_COLUMNS:
        have = {r["name"] for r in con.execute(f"PRAGMA table_info({table})")}
        if column not in have:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
    # notes written by the removed one-time import; they only named their origin
    con.execute("UPDATE tariffs SET note = NULL WHERE note IN (?, ?)", STALE_NOTES)


def rows(con, sql, args=()):
    return [dict(r) for r in con.execute(sql, args)]


def insert(con, table, fields, data) -> int:
    cols = ", ".join(fields)
    marks = ", ".join("?" for _ in fields)
    cur = con.execute(
        f"INSERT INTO {table} ({cols}) VALUES ({marks})", [data.get(f) for f in fields]
    )
    return cur.lastrowid


def update(con, table, fields, row_id, data) -> bool:
    sets = ", ".join(f"{f} = ?" for f in fields)
    cur = con.execute(
        f"UPDATE {table} SET {sets} WHERE id = ?", [data.get(f) for f in fields] + [row_id]
    )
    return cur.rowcount > 0


def get_setting(con, key, default=None):
    row = con.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return default if row is None else row["value"]


def set_setting(con, key, value):
    con.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def meter_for(con, kind, create_label=None):
    row = con.execute(
        "SELECT id FROM meters WHERE kind = ? ORDER BY active_to IS NOT NULL, id DESC", (kind,)
    ).fetchone()
    if row:
        return row["id"]
    if create_label is None:
        return None
    return insert(con, "meters", ("label", "kind"), {"label": create_label, "kind": kind})


def fill_hut_yields(con, values):
    """Store the hut's yield for months that have none yet; never overwrite.

    ``values`` maps month -> kWh. Only months that are already captured get a
    value. Returns the months written.
    """
    written = []
    for month, kwh in sorted(values.items()):
        cur = con.execute(
            "UPDATE monthly_values SET hut_yield = ? WHERE month = ? AND hut_yield IS NULL", (kwh, month)
        )
        if cur.rowcount:
            written.append(month)
    return written


def ensure_default_meters(con):
    for label, kind in DEFAULT_METERS:
        meter_for(con, kind, create_label=label)


def month_rows(con):
    """Monthly values joined with the meter readings of that month."""
    months = {r["month"]: r for r in rows(con, "SELECT * FROM monthly_values")}
    for r in rows(
        con,
        "SELECT r.month, r.date, r.value, r.source, m.kind FROM readings r "
        "JOIN meters m ON m.id = r.meter_id",
    ):
        row = months.setdefault(r["month"], {"month": r["month"], "reading_date": r["date"]})
        row[READING_KINDS[r["kind"]]] = r["value"]
        if not row.get("reading_date"):
            row["reading_date"] = r["date"]
    return [months[m] for m in sorted(months)]


def save_month(con, month, data, source="manual"):
    """Write the fields of ``data``; a field that is not in it stays as stored.

    Only a field that is given as None is cleared. A form that does not show a
    value (a retired heat meter) therefore cannot delete it (Doc 164 §8.8).
    """
    con.execute("INSERT INTO monthly_values (month) VALUES (?) ON CONFLICT(month) DO NOTHING", (month,))
    given = [f for f in MONTH_VALUE_FIELDS if f in data]
    if given:
        sets = ", ".join(f"{f} = ?" for f in given)
        con.execute(f"UPDATE monthly_values SET {sets} WHERE month = ?", [data[f] for f in given] + [month])
    labels = {"grid": "Hausstrom", "feed_in": "Einspeisung", "heat": "Wärmestrom"}
    stored_date = con.execute("SELECT reading_date FROM monthly_values WHERE month = ?", (month,)).fetchone()["reading_date"]
    for kind, field in READING_KINDS.items():
        if field not in data:
            continue
        value = data[field]
        if value is None:
            con.execute("DELETE FROM readings WHERE month = ? AND meter_id IN (SELECT id FROM meters WHERE kind = ?)", (month, kind))
            continue
        # the meter this month was read from, else the one in use
        row = con.execute(
            "SELECT r.meter_id FROM readings r JOIN meters m ON m.id = r.meter_id WHERE r.month = ? AND m.kind = ? "
            "ORDER BY r.id DESC", (month, kind)
        ).fetchone()
        meter_id = row["meter_id"] if row else meter_for(con, kind, create_label=labels[kind])
        con.execute(
            "INSERT INTO readings (meter_id, month, date, value, source) VALUES (?, ?, ?, ?, ?) "
            "ON CONFLICT(meter_id, month) DO UPDATE SET date = excluded.date, "
            "value = excluded.value, source = excluded.source",
            (meter_id, month, stored_date, value, source),
        )


def delete_month(con, month):
    con.execute("DELETE FROM readings WHERE month = ?", (month,))
    con.execute("DELETE FROM monthly_values WHERE month = ?", (month,))
