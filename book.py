import json
import re
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

RESERVED = {"row_id"}


def load_config(path):
    config = json.loads(Path(path).read_text(encoding="utf-8"))
    if not config.get("endpoints"):
        raise SystemExit(f"Add at least one API link under 'endpoints' in {path}")
    config.setdefault("records_key", None)
    config.setdefault("headers", {})
    config.setdefault("database", "data.db")
    config.setdefault("table", "records")
    config.setdefault("delay_seconds", 2.5)
    config.setdefault("timeout_seconds", 15)
    config.setdefault("max_retries", 3)
    config.setdefault("preview_rows", 50)
    return config


def normalize_endpoints(config):
    endpoints = []
    for item in config["endpoints"]:
        if isinstance(item, str):
            item = {"url": item}
        if not item.get("url"):
            raise SystemExit("Every endpoint needs a 'url'")
        endpoints.append({
            "url": item["url"],
            "params": item.get("params", {}),
            "records_key": item.get("records_key", config["records_key"]),
        })
    return endpoints


def fetch_json(session, endpoint, config):
    for attempt in range(1, config["max_retries"] + 1):
        response = session.get(
            endpoint["url"],
            params=endpoint["params"],
            timeout=config["timeout_seconds"],
        )
        if response.status_code == 429 or response.status_code >= 500:
            wait = 2 ** attempt
            print(f"  HTTP {response.status_code}, retrying in {wait}s...")
            time.sleep(wait)
            continue
        response.raise_for_status()
        return response.json()
    raise RuntimeError(f"Gave up after {config['max_retries']} attempts")


def find_records(payload, records_key):
    if records_key:
        for key in records_key.split("."):
            payload = payload[key]
    elif isinstance(payload, dict):
        lists = [
            v for v in payload.values()
            if isinstance(v, list) and v and all(isinstance(x, dict) for x in v)
        ]
        payload = lists[0] if len(lists) == 1 else [payload]

    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list) or not all(isinstance(r, dict) for r in payload):
        raise ValueError("expected a list of objects at the records key")
    return payload


def safe_name(name):
    cleaned = re.sub(r"\W+", "_", str(name)).strip("_").lower()
    if not cleaned or cleaned[0].isdigit():
        cleaned = "f_" + cleaned
    return cleaned


def infer_columns(records):
    keys = []
    for record in records:
        for key in record:
            if key not in keys:
                keys.append(key)

    columns, used = [], set(RESERVED)
    for key in keys:
        base = safe_name(key)
        name, n = base, 2
        while name in used:
            name = f"{base}_{n}"
            n += 1
        used.add(name)

        values = [r[key] for r in records if r.get(key) is not None]
        if values and all(isinstance(v, (bool, int)) for v in values):
            sql_type = "INTEGER"
        elif values and all(isinstance(v, (bool, int, float)) for v in values):
            sql_type = "REAL"
        else:
            sql_type = "TEXT"
        columns.append((key, name, sql_type))
    return columns


def to_db_value(value):
    if isinstance(value, (dict, list)):
        return json.dumps(value)
    return value


def store(conn, table, records, columns):
    conn.execute(f'DROP TABLE IF EXISTS "{table}"')
    column_sql = ", ".join(f'"{name}" {sql_type}' for _, name, sql_type in columns)
    conn.execute(
        f'CREATE TABLE "{table}" (row_id INTEGER PRIMARY KEY AUTOINCREMENT, {column_sql})'
    )

    names = ", ".join(f'"{name}"' for _, name, _ in columns)
    marks = ", ".join("?" for _ in columns)
    rows = [
        [to_db_value(record.get(original)) for original, _, _ in columns]
        for record in records
    ]
    conn.executemany(f'INSERT INTO "{table}" ({names}) VALUES ({marks})', rows)
    conn.commit()


def clip(value, width=60):
    text = "" if value is None else str(value)
    return text if len(text) <= width else text[: width - 3] + "..."


def show(conn, table, database, limit):
    cursor = conn.execute(f'SELECT * FROM "{table}" LIMIT ?', (limit,))
    headers = [d[0] for d in cursor.description]
    rows = [[clip(v) for v in row] for row in cursor.fetchall()]
    total = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]

    widths = [
        max([len(h)] + [len(row[i]) for row in rows])
        for i, h in enumerate(headers)
    ]
    line = " | ".join(h.ljust(w) for h, w in zip(headers, widths))
    print(line)
    print("-" * len(line))
    for row in rows:
        print(" | ".join(v.ljust(w) for v, w in zip(row, widths)))
    print(f"\nShowing {len(rows)} of {total} rows in '{table}' ({database})")


def main():
    config_path = sys.argv[1] if len(sys.argv) > 1 else "config.json"
    config = load_config(config_path)
    endpoints = normalize_endpoints(config)

    session = requests.Session()
    session.headers.update({
        "Accept": "application/json",
        "User-Agent": "api-to-sqlite/1.0",
        **config["headers"],
    })

    all_records = []
    for index, endpoint in enumerate(endpoints):
        if index:
            time.sleep(config["delay_seconds"])
        print(f"Fetching {endpoint['url']} {endpoint['params'] or ''}")
        try:
            payload = fetch_json(session, endpoint, config)
            records = find_records(payload, endpoint["records_key"])
        except (requests.RequestException, RuntimeError, KeyError,
                ValueError, TypeError) as error:
            print(f"  Skipped: {error}")
            continue

        fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for record in records:
            row = dict(record)
            row["meta_source"] = endpoint["url"]
            row["meta_fetched_at"] = fetched_at
            all_records.append(row)
        print(f"  {len(records)} record(s)")

    if not all_records:
        print("No records to store.")
        return

    table = safe_name(config["table"])
    columns = infer_columns(all_records)
    conn = sqlite3.connect(config["database"])
    try:
        store(conn, table, all_records, columns)
        show(conn, table, config["database"], config["preview_rows"])
    finally:
        conn.close()


if __name__ == "__main__":
    main()