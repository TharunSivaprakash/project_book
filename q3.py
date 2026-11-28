import csv
import sqlite3
from pathlib import Path

from common import HERE, load_config, show_table


def main():
    section = load_config()["csv_import"]
    path = HERE / section["file"]
    if not path.exists():
        raise SystemExit(f"CSV file not found: {path}")

    name_col, email_col = section["name_column"], section["email_column"]
    table = section["table"]

    conn = sqlite3.connect(section["database"])
    try:
        conn.execute(
            f'CREATE TABLE IF NOT EXISTS "{table}" ('
            "id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "name TEXT NOT NULL, email TEXT NOT NULL UNIQUE)"
        )

        inserted = skipped = 0
        with path.open(newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            if not {name_col, email_col} <= set(reader.fieldnames or []):
                raise SystemExit(f"CSV must have '{name_col}' and '{email_col}' columns")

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
    finally:
        conn.close()

    print(f"Inserted {inserted} user(s), skipped {skipped} (blank or duplicate).\n")
    show_table(section["database"], table)


if __name__ == "__main__":
    main()