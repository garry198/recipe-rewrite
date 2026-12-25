"""Restore titles from a clean_titles JSONL backup. Preview by default."""
import argparse
import sys
from contextlib import closing
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.clean_titles import SCOPE, write_batches
from tools.name_normalize import clean_dish_title
from tools.rollback_translate import get_db_connection, load_backup_rows


def rollback(db, backup, *, apply=False, include_draft=False):
    rows = load_backup_rows(backup)
    with closing(db.cursor()) as cur:
        cur.execute(f"SELECT id, dish_name_variant FROM recipe_rewrite WHERE {SCOPE}",
                    (int(include_draft),))
        current = dict(cur.fetchall())
    db.rollback()
    changes = []
    conflicts = []
    seen = set()
    for row in rows:
        rid, old = row["id"], row["dish_name_variant"]
        expected = clean_dish_title(old)
        if rid in seen or expected == old:
            raise ValueError(f"Invalid backup entry for {rid}")
        seen.add(rid)
        if current.get(rid) == old:
            continue  # already restored or batch never committed
        if current.get(rid) != expected:
            conflicts.append(rid)
        else:
            changes.append((rid, expected, old))
    if apply and changes:
        write_batches(db, changes, include_draft)
    return dict(restore=len(changes), skipped_ids=conflicts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup", required=True, type=Path)
    parser.add_argument("--include-draft", action="store_true")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    with closing(get_db_connection()) as db:
        result = rollback(db, args.backup, apply=args.apply, include_draft=args.include_draft)
    print("Apply" if args.apply else "Dry-run", result)
    if result["skipped_ids"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
