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
    try:
        dialect = csv.Sniffer().sniff(text[:2048], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel

    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    found = {h.strip().lower(): h for h in (reader.fieldnames or [])}
    if name_col.lower() not in found or email_col.lower() not in found:
        raise ValueError(
            f"Need columns '{name_col}' and '{email_col}'. "
            f"The first row contains: {list(found) or 'nothing'}"
        )
    name_key, email_key = found[name_col.lower()], found[email_col.lower()]

    conn = sqlite3.connect(section["database"])
    try:
        conn.execute(
            f'CREATE TABLE IF NOT EXISTS "{table}" ('
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "name TEXT NOT NULL, email TEXT NOT NULL UNIQUE)"
        )
        inserted = skipped = 0
        for row in reader:
            name = (row.get(name_key) or "").strip()
            email = (row.get(email_key) or "").strip().lower()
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
            ax.set_xticks(range(len(names)))
            ax.set_xticklabels([n[:30] for n in names], rotation=45, ha="right")
            ax.axhline(average, color="red", linestyle="--", label=f"Average: {average:.2f}")
            ax.bar_label(bars, fmt="%.1f", padding=3)
            ax.set_title(section["chart_title"])
            ax.set_ylabel("Score")
            ax.legend()
            fig.tight_layout()
            st.pyplot(fig)
            plt.close(fig)
        except Exception as error:
            st.error(f"Could not load scores: {error}")


def csv_tab():
    section = CONFIG["csv_import"]
    st.subheader("Import users from a CSV into SQLite")
    upload = st.file_uploader("Upload a CSV with name and email columns", type="csv")
    if st.button("Import"):
        try:
            if upload is not None:
                text = upload.getvalue().decode("utf-8-sig")
            else:
                text = (HERE / section["file"]).read_text(encoding="utf-8-sig")
            inserted, skipped = import_users(text, section)
            st.success(f"Inserted {inserted} user(s), skipped {skipped} (blank or duplicate).")
        except Exception as error:
            st.error(f"Import failed: {error}")
    st.dataframe(read_table(section["database"], section["table"]))


def scripture_tab():
    section = CONFIG["scripture"]
    names = section["translations"]
    st.subheader("Bible verse lookup, saved to SQLite")
    with st.form("lookup"):
        reference = st.text_input("Book, chapter and verse", placeholder="john 3:16")
        translation = st.selectbox(
            "Translation",
            options=list(names),
            index=list(names).index(section["default_translation"]),
            format_func=lambda code: names[code],
        )
        submitted = st.form_submit_button("Get verse")

    if submitted:
        reference = reference.strip()
        if not reference:
            st.warning("Type a reference such as john 3:16 or matt 25:31-33,46.")
        else:
            try:
                url = f"{section['api_base_url'].rstrip('/')}/{quote(reference, safe=' :,-')}"
                payload = fetch_json(url, {"translation": translation}, CONFIG)
                records = get_records(payload, section["records_key"])
                if not records:
                    st.info("The API returned no verses for that reference.")
                else:
                    fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                    rows = []
                    for record in records:
                        row = dict(record)
                        row["meta_reference"] = reference
                        row["meta_translation"] = names[translation]
                        row["meta_fetched_at"] = fetched_at
                        rows.append(row)
                    append_rows(section["database"], section["table"], rows)
                    st.success(f"Saved {len(rows)} verse(s).")
                    st.dataframe(pd.DataFrame(rows))
            except Exception as error:
                st.error(f"Lookup failed: {error}")

    st.markdown("**Stored lookups**")
    st.dataframe(read_table(section["database"], section["table"]))


st.title("Assignment")
tab1, tab2, tab3, tab4 = st.tabs([
    "1. Books",
    "2. Scores chart",
    "3. CSV import",
    "4. Bible lookup",
])
with tab1:
    books_tab()
with tab2:
    scores_tab()
with tab3:
    csv_tab()
with tab4:
    scripture_tab()
