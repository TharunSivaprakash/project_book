import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import requests
import streamlit as st

from book import fetch_json, find_records, infer_columns, safe_name, to_db_value

st.set_page_config(page_title="Scripture lookup", layout="wide")

CONFIG = json.loads(Path("config.json").read_text(encoding="utf-8"))
DATABASE = CONFIG["database"]
TABLE = safe_name(CONFIG["table"])
TRANSLATIONS = CONFIG["translations"]
DEFAULT = CONFIG["default_translation"]


def fetch_verses(reference, translation):
    session = requests.Session()
    session.headers.update({
        "Accept": "application/json",
        "User-Agent": "scripture-lookup/1.0",
        **CONFIG["headers"],
    })
    endpoint = {
        "url": f"{CONFIG['api_base_url'].rstrip('/')}/{quote(reference, safe=' :,-')}",
        "params": {"translation": translation},
    }
    payload = fetch_json(session, endpoint, CONFIG)
    return find_records(payload, CONFIG["records_key"])


def save_records(records):
    conn = sqlite3.connect(DATABASE)
    try:
        conn.execute(
            f'CREATE TABLE IF NOT EXISTS "{TABLE}" '
            f'(row_id INTEGER PRIMARY KEY AUTOINCREMENT)'
        )
        existing = {row[1] for row in conn.execute(f'PRAGMA table_info("{TABLE}")')}
        columns = infer_columns(records)
        for _, name, sql_type in columns:
            if name not in existing:
                conn.execute(f'ALTER TABLE "{TABLE}" ADD COLUMN "{name}" {sql_type}')

        names = ", ".join(f'"{name}"' for _, name, _ in columns)
        marks = ", ".join("?" for _ in columns)
        rows = [
            [to_db_value(record.get(original)) for original, _, _ in columns]
            for record in records
        ]
        conn.executemany(f'INSERT INTO "{TABLE}" ({names}) VALUES ({marks})', rows)
        conn.commit()
    finally:
        conn.close()


def load_history():
    conn = sqlite3.connect(DATABASE)
    try:
        return pd.read_sql_query(
            f'SELECT * FROM "{TABLE}" ORDER BY row_id DESC', conn
        )
    except pd.errors.DatabaseError:
        return pd.DataFrame()
    finally:
        conn.close()


st.title("Scripture lookup")

with st.form("lookup"):
    reference = st.text_input("Book, chapter and verse", placeholder="john 3:16")
    translation = st.selectbox(
        "Translation", TRANSLATIONS, index=TRANSLATIONS.index(DEFAULT)
    )
    submitted = st.form_submit_button("Get verse")

if submitted:
    reference = reference.strip()
    if not reference:
        st.warning("Type a reference such as john 3:16 or matt 25:31-33,46.")
    else:
        try:
            records = fetch_verses(reference, translation)
            if not records:
                st.info("The API returned no verses for that reference.")
            else:
                fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
                for record in records:
                    record["meta_reference"] = reference
                    record["meta_translation"] = translation
                    record["meta_fetched_at"] = fetched_at
                save_records(records)
                st.success(f"Saved {len(records)} verse(s) to '{TABLE}' in {DATABASE}")
                st.dataframe(pd.DataFrame(records), use_container_width=True)
        except requests.HTTPError as error:
            st.error(f"The API did not accept that reference: {error}")
        except requests.RequestException as error:
            st.error(f"Could not reach the API: {error}")
        except (RuntimeError, ValueError, KeyError) as error:
            st.error(f"Unexpected response: {error}")

st.subheader("Stored verses")
history = load_history()
if history.empty:
    st.info("Nothing stored yet. Look up a verse above.")
else:
    st.dataframe(history, use_container_width=True)
    st.caption(f"{len(history)} rows in '{TABLE}' ({DATABASE})")