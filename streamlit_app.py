import csv
import io
import sqlite3
from datetime import datetime, timezone
from urllib.parse import quote

import matplotlib.pyplot as plt
import pandas as pd
import streamlit as st

from common import HERE, column_types, fetch_json, get_records, load_config, store

st.set_page_config(page_title="Assignment", layout="wide")
CONFIG = load_config()


def read_table(db_path, table):
    conn = sqlite3.connect(db_path)
    try:
        return pd.read_sql_query(f'SELECT * FROM "{table}"', conn)
    except pd.errors.DatabaseError:
        return pd.DataFrame()
    finally:
        conn.close()


def append_rows(db_path, table, records):
    types = column_types(records)
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            f'CREATE TABLE IF NOT EXISTS "{table}" '
            "(id INTEGER PRIMARY KEY AUTOINCREMENT)"
        )
        existing = {r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')}
        for column, sql_type in types.items():
            if column not in existing:
                conn.execute(f'ALTER TABLE "{table}" ADD COLUMN "{column}" {sql_type}')
        names = ", ".join(f'"{c}"' for c in types)
        marks = ", ".join("?" for _ in types)
        conn.executemany(
            f'INSERT INTO "{table}" ({names}) VALUES ({marks})',
            [[r.get(c) for c in types] for r in records],
        )
        conn.commit()
    finally:
        conn.close()


def import_users(text, section):
    name_col, email_col, table = (
        section["name_column"], section["email_column"], section["table"]
    )
    conn = sqlite3.connect(section["database"])
    try:
        conn.execute(
            f'CREATE TABLE IF NOT EXISTS "{table}" ('
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "name TEXT NOT NULL, email TEXT NOT NULL UNIQUE)"
        )
        reader = csv.DictReader(io.StringIO(text))
        if not {name_col, email_col} <= set(reader.fieldnames or []):
            raise ValueError(f"CSV must have '{name_col}' and '{email_col}' columns")

        inserted = skipped = 0
        for row in reader:
            name = (row.get(name_col) or "").strip()
            email = (row.get(email_col) or "").strip().lower()
            if not name or not email:
                skipped += 1
                continue
            cursor = conn.execute(
                f'INSERT OR IGNORE INTO "{table}" (name, email) VALUES (?, ?)',
                (name, email),
            )
            inserted += cursor.rowcount
            skipped += 1 - cursor.rowcount
        conn.commit()
        return inserted, skipped
    finally:
        conn.close()


def books_tab():
    section = CONFIG["books"]
    st.subheader("Books from an API, saved to SQLite")
    if st.button("Fetch books"):
        try:
            payload = fetch_json(section["url"], section["params"], CONFIG)
            records = get_records(payload, section["records_key"])
            rows = []
            for record in records:
                row = {}
                for column, api_key in section["columns"].items():
                    value = record.get(api_key)
                    if isinstance(value, list):
                        value = ", ".join(str(v) for v in value)
                    row[column] = value
                rows.append(row)
            if rows:
                store(section["database"], section["table"], rows, column_types(rows))
                st.success(f"Saved {len(rows)} book(s).")
            else:
                st.info("The API returned no books.")
        except Exception as error:
            st.error(f"Could not fetch books: {error}")
    st.dataframe(read_table(section["database"], section["table"]))


def scores_tab():
    section = CONFIG["scores"]
    st.subheader("Student scores: average and bar chart")
    if st.button("Load scores"):
        try:
            payload = fetch_json(section["url"], section["params"], CONFIG)
            records = get_records(payload, section["records_key"])

            students, skipped = [], 0
            for record in records:
                try:
                    students.append((
                        str(record.get(section["name_field"])),
                        float(record.get(section["score_field"])),
                    ))
                except (TypeError, ValueError):
                    skipped += 1

            if not students:
                st.warning("No valid scores found.")
                return

            average = sum(score for _, score in students) / len(students)
            col1, col2 = st.columns(2)
            col1.metric("Students", len(students))
            col2.metric("Average score", f"{average:.2f}")
            st.caption(f"Used {len(students)} record(s), skipped {skipped}")

            names = [name for name, _ in students]
            values = [score for _, score in students]
            fig, ax = plt.subplots(figsize=(max(8, len(names) * 0.7), 6))
            bars = ax.bar(range(len(names)), values, color="steelblue")
