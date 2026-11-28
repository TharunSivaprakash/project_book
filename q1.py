from common import column_types, fetch_json, get_records, load_config, show_table, store


def main():
    config = load_config()
    section = config["books"]

    payload = fetch_json(section["url"], section["params"], config)
    records = get_records(payload, section["records_key"])
    if not records:
        raise SystemExit("The API returned no books.")

    rows = []
    for record in records:
        row = {}
        for column, api_key in section["columns"].items():
            value = record.get(api_key)
            if isinstance(value, list):
                value = ", ".join(str(v) for v in value)
            row[column] = value
        rows.append(row)

    store(section["database"], section["table"], rows, column_types(rows))
    print(f"Saved {len(rows)} book(s).\n")
    show_table(section["database"], section["table"])


if __name__ == "__main__":
    main()