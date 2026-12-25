"""Preview or apply r41 title cleanup to US rewrite rows."""
import argparse
import csv
import json
import sys
from collections import defaultdict
from contextlib import closing
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from tools.name_normalize import title_cleanup
from tools.rollback_translate import get_db_connection, load_wave_ids

SCOPE = "market='US' AND locale='en_US' AND (status='active' OR (?=1 AND status='draft'))"


def write_batches(db, changes, include_draft, batch_size=200):
    """Use exact title comparisons even under a case-insensitive DB collation."""
    sql = f"""UPDATE recipe_rewrite SET dish_name_variant=?
              WHERE id=? AND HEX(dish_name_variant)=HEX(?) AND {SCOPE}"""
    with closing(db.cursor()) as cur:
        for start in range(0, len(changes), batch_size):
            try:
                for rid, old, new in changes[start:start + batch_size]:
                    cur.execute(sql, (new, rid, old, int(include_draft)))
                    if cur.rowcount != 1:
                        raise RuntimeError(f"Conflict at rewrite id {rid}, batch rolled back")
                db.commit()
            except Exception:
                db.rollback()
                raise


def run(db, *, ids=None, include_draft=False, apply=False, root=ROOT):
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    report = root / "logs" / f"clean_titles_{stamp}.csv"
    report.parent.mkdir(parents=True, exist_ok=True)
    changes, backup = [], []
    groups = defaultdict(list)
    protected = 0
    # Include unselected rows in collision detection, never in the update list.
    with closing(db.cursor()) as cur:
        cur.execute(f"""SELECT id, recipe_id, dish_name_variant, updated_at, status
                        FROM recipe_rewrite WHERE {SCOPE} ORDER BY id""", (int(include_draft),))
        rows = cur.fetchall()
    db.rollback()  # end the read transaction before backup
    with report.open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(["id", "recipe_id", "было", "стало", "причина"])
        for rid, recipe_id, old, updated, status in rows:
            new = old
            if ids is None or rid in ids:
                new, reason = title_cleanup(old)
                if reason:
                    writer.writerow([rid, recipe_id, old, new, reason])
                protected += reason == "protected"
                if new != old:
                    changes.append((rid, old, new))
                    backup.append(dict(id=rid, dish_name_variant=old, updated_at=updated))
            if new:
                groups[new.casefold()].append((new, rid, recipe_id, status))

    duplicates = {new.casefold() for _, _, new in changes if len(groups[new.casefold()]) > 1}
    if not apply:
        preview = report.with_name(f"{report.stem}_dups.csv")
        with preview.open("x", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream, delimiter=";")
            writer.writerow(["стало", "id", "recipe_id", "status"])
            for key in sorted(duplicates):
                writer.writerows(groups[key])
        print(preview)
    if apply and changes:
        path = root / "backups" / f"clean_titles_{stamp}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as stream:
            for row in backup:
                stream.write(json.dumps(row, default=str, ensure_ascii=False) + "\n")
        print(path, flush=True)
        write_batches(db, changes, include_draft)
    print(report)
    return dict(changed=len(changes), duplicate_titles=len(duplicates), protected=protected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ids-file", type=Path)
    parser.add_argument("--include-draft", action="store_true")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    ids = set(load_wave_ids(args.ids_file)) if args.ids_file else None
    if ids == set():
        parser.error("No rewrite IDs in file")
    with closing(get_db_connection()) as db:
        print("Apply" if args.apply else "Dry-run",
              run(db, ids=ids, include_draft=args.include_draft, apply=args.apply))


if __name__ == "__main__":
    main()
