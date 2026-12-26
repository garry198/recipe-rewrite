"""Scan paired instructions offline. CSV goes to stdout, distribution to stderr."""
import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from checks import longest_source_overlap


def scan(stream, output, summary):
    dialect = csv.Sniffer().sniff(stream.readline(), delimiters=",;\t|")
    stream.seek(0)
    rows = csv.DictReader(stream, dialect=dialect)
    if not {"id", "source_instructions", "rewrite_instructions"}.issubset(rows.fieldnames or []):
        raise ValueError("Expected id,source_instructions,rewrite_instructions")
    writer = csv.writer(output, delimiter=";", lineterminator="\n")
    writer.writerow(["id", "слов", "фрагмент"])
    counts = {8: 0, 12: 0, 15: 0}
    total = 0
    for row in rows:
        size, fragment = longest_source_overlap(row["source_instructions"], row["rewrite_instructions"])
        writer.writerow([row["id"], size, fragment])
        total += 1
        for threshold in counts:
            counts[threshold] += size >= threshold
    for threshold, count in counts.items():
        print(f"≥{threshold}: {count}/{total} ({count / total if total else 0:.1%})", file=summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", newline="")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        with args.csv.open(encoding="utf-8-sig", newline="") as stream:
            scan(stream, sys.stdout, sys.stderr)
    except (OSError, ValueError, csv.Error) as error:
        parser.error(str(error))
