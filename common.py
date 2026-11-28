import json
import re
import sqlite3
import time
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent


def load_config(path=None):
    path = Path(path) if path else HERE / "config.json"
    config = json.loads(path.read_text(encoding="utf-8"))
    config.setdefault("headers", {})
    config.setdefault("timeout_seconds", 15)
    config.setdefault("max_retries", 3)
    return config


def fetch_json(url, params, config):
    if not url.startswith(("http://", "https://")):
        return json.loads((HERE / url).read_text(encoding="utf-8"))

    headers = {"Accept": "application/json", **config["headers"]}
    for attempt in range(1, config["max_retries"] + 1):
        response = requests.get(
            url, params=params, headers=headers, timeout=config["timeout_seconds"]
        )
        if response.status_code == 429 or response.status_code >= 500:
            wait = 2 ** attempt
            print(f"HTTP {response.status_code}, retrying in {wait}s...")
            time.sleep(wait)
            continue
        response.raise_for_status()
        return response.json()
    raise RuntimeError(f"Gave up after {config['max_retries']} attempts")


def get_records(payload, records_key):
    value = payload
    for key in records_key.split("."):
        value = value[key]
    if not isinstance(value, list):
        raise ValueError(f"'{records_key}' in the response is not a list")
    return value


def column_types(rows):
    types = {}
    for column in rows[0]:
        values = [r[column] for r in rows if r[column] is not None]
        if values and all(isinstance(v, int) and not isinstance(v, bool) for v in values):
            types[column] = "INTEGER"
        elif values and all(
            isinstance(v, (int, float)) and not isinstance(v, bool) for v in values
        ):
            types[column] = "REAL"
        else:
            types[column] = "TEXT"
    return types


def store(db_path, table, rows, types):
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(f'DROP TABLE IF EXISTS "{table}"')
        defs = ", ".join(f'"{c}" {t}' for c, t in types.items())
        conn.execute(
            f'CREATE TABLE "{table}" (id INTEGER PRIMARY KEY AUTOINCREMENT, {defs})'
        )
        names = ", ".join(f'"{c}"' for c in types)
        marks = ", ".join("?" for _ in types)
        conn.executemany(
            f'INSERT INTO "{table}" ({names}) VALUES ({marks})',
            [[row[c] for c in types] for row in rows],
        )
        conn.commit()
    finally:
        conn.close()


def clip(value, width=50):
    text = "" if value is None else str(value)
    return text if len(text) <= width else text[: width - 3] + "..."


def show_table(db_path, table):
    conn = sqlite3.connect(db_path)
    try:
        cursor = conn.execute(f'SELECT * FROM "{table}"')
        headers = [d[0] for d in cursor.description]
        rows = [[clip(v) for v in r] for r in cursor.fetchall()]
    finally:
        conn.close()

    widths = [max([len(h)] + [len(r[i]) for r in rows]) for i, h in enumerate(headers)]
    print(" | ".join(h.ljust(w) for h, w in zip(headers, widths)))
    print("-+-".join("-" * w for w in widths))
    for r in rows:
        print(" | ".join(v.ljust(w) for v, w in zip(r, widths)))
    print(f"\n{len(rows)} row(s) in '{table}' ({db_path})")
