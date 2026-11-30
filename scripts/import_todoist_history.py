"""Add foods you keep buying to the pantry, from the Todoist grocery list's completed items.

    .venv/bin/python scripts/import_todoist_history.py            # dry run: shows what it would do
    .venv/bin/python scripts/import_todoist_history.py --apply    # does it

Reads Todoist (never writes to it). An item counts when it was completed MIN times or more (default 2). Items already in the
pantry (by name, alias or singular/plural) are skipped; generic placeholders ("snacks") are held back; "X sticks" style variants of an
existing item become an alias of it. New items start as "not set", so nothing claims you have them.
"""
import argparse
import collections
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from larder import categorize, db, pantry  # noqa: E402
from larder.parse import clean_name, todoist_key  # noqa: E402
from larder.todoist import Todoist  # noqa: E402

GENERIC = {"snack", "kid snack", "lunch snack", "treat", "frozen treat", "stuff", "groceries", "food", "lunch", "dinner"}


def completed(t: Todoist) -> list[dict]:
    end, seen, out = datetime.now(timezone.utc) + timedelta(days=1), set(), []
    for _ in range(12):                                          # the API allows ~3 months per query; walk back
        start = end - timedelta(days=85)
        items = t._paged("/tasks/completed/by_completion_date", {"project_id": t.project_id, "since": start.strftime("%Y-%m-%dT%H:%M:%SZ"), "until": end.strftime("%Y-%m-%dT%H:%M:%SZ")})
        for x in items:
            i = x.get("id") or x.get("task_id")
            if i not in seen:
                seen.add(i)
                out.append(x)
        end = start
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--min", type=int, default=2)
    a = ap.parse_args()
    con = db.connect()
    groups = collections.defaultdict(list)
    for x in completed(Todoist()):
        k = todoist_key(x["content"])
        if k:
            groups[k].append(x["content"].strip().lower())
    to_add, aliased, skipped, held = [], [], [], []
    for k, names in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        if len(names) < a.min:
            continue
        if k in GENERIC:
            held.append(k); continue
        if pantry.find_ingredient(con, k):
            skipped.append(k); continue
        base = k.rsplit(" ", 1)[0] if k.endswith((" stick", " slice", " piece")) else None
        if base and pantry.find_ingredient(con, base):
            aliased.append((names[0], pantry.find_ingredient(con, base)["id"], base)); continue
        spelling = collections.Counter(clean_name(n) or n for n in names).most_common(1)[0][0]      # most common spelling, minus quantities
        to_add.append((k, spelling, len(names)))
    print(f"already in pantry (skipped): {len(skipped)}")
    print(f"held back as generic: {held}")
    print(f"alias of an existing item: {[(n, b) for n, _, b in aliased]}")
    print(f"new pantry items ({len(to_add)}): {[f'{s} ({n}x)' for _, s, n in to_add]}")
    if not a.apply:
        print("\ndry run: nothing changed. Re-run with --apply.")
        return
    for nm, ing_id, _b in aliased:
        pantry.add_alias(con, ing_id, nm)
    for k, spelling, _n in to_add:
        pantry.ensure_ingredient(con, spelling)
    con.commit()
    print("filing new items into store sections:", categorize.run(con), "answered by the model")
    print("done.")


if __name__ == "__main__":
    main()
