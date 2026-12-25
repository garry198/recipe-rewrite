"""Офлайн: scan_safety_brand.py recipes.csv (UTF-8, id,dish_name,ingredients,instructions)."""
import argparse
import csv
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from checks import brand_check, safety_temp_check


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_file", type=Path)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    writer = csv.writer(sys.stdout, delimiter=";", lineterminator="\n")
    with args.csv_file.open(encoding="utf-8-sig", newline="") as source:
        reader = csv.DictReader(source, skipinitialspace=True)
        required = {"id", "dish_name", "ingredients", "instructions"}
        if not required.issubset(reader.fieldnames or []):
            parser.error("Ожидаются столбцы id,dish_name,ingredients,instructions")
        for row in reader:
            if any(row[key] is None for key in required) or None in row:
                parser.error(f"Неверное число полей в строке {reader.line_num}")
            ingredients, instructions = row["ingredients"], row["instructions"]
            warnings = safety_temp_check(ingredients, instructions)
            warnings.extend(brand_check(ingredients, instructions, row["dish_name"]))
            for warning in warnings:
                label, reason = warning.split(": ", 1)
                writer.writerow([row["id"], label, reason])


if __name__ == "__main__":
    main()
