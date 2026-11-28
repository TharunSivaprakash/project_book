import matplotlib.pyplot as plt

from common import fetch_json, get_records, load_config


def main():
    config = load_config()
    section = config["scores"]

    payload = fetch_json(section["url"], section["params"], config)
    records = get_records(payload, section["records_key"])

    students, skipped = [], 0
    for record in records:
        name = record.get(section["name_field"])
        try:
            students.append((str(name), float(record.get(section["score_field"]))))
        except (TypeError, ValueError):
            skipped += 1

    if not students:
        raise SystemExit("No valid scores found.")

    average = sum(score for _, score in students) / len(students)
    print(f"Records used: {len(students)}")
    print(f"Skipped (no valid score): {skipped}")
    print(f"Average score: {average:.2f}")

    names = [name for name, _ in students]
    scores = [score for _, score in students]

    fig, ax = plt.subplots(figsize=(max(8, len(names) * 0.7), 6))
    bars = ax.bar(range(len(names)), scores, color="steelblue")
    ax.set_xticks(range(len(names)))
    ax.set_xticklabels([n[:30] for n in names], rotation=45, ha="right")
    ax.axhline(average, color="red", linestyle="--", label=f"Average: {average:.2f}")
    ax.bar_label(bars, fmt="%.1f", padding=3)
    ax.set_title(section["chart_title"])
    ax.set_ylabel("Score")
    ax.legend()
    fig.tight_layout()
    fig.savefig(section["chart_file"], dpi=150)
    plt.close(fig)
    print(f"Chart saved to {section['chart_file']}")


if __name__ == "__main__":
    main()