"""Read-only probe: which Paprika cloud endpoints answer for this account, and what fields they return.

    cd ~/projects/larder && .venv/bin/python scripts/paprika_probe.py

Only GETs (plus the login). Prints counts and field names, never values, so it is safe to paste the output.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from larder import db                      # noqa: E402
from larder.paprika import Paprika, PaprikaError  # noqa: E402

PATHS = [
    "/v2/sync/status/", "/v2/sync/recipes/", "/v2/sync/categories/", "/v2/sync/pantry/", "/v2/sync/groceries/",
    "/v2/sync/grocerylists/", "/v2/sync/groceryaisles/", "/v2/sync/groceryingredients/", "/v2/sync/meals/",
    "/v2/sync/mealtypes/", "/v2/sync/menus/", "/v2/sync/menuitems/", "/v2/sync/bookmarks/", "/v2/sync/photos/",
    "/v1/sync/groceries/", "/v1/sync/meals/",
]


def main():
    con = db.connect()
    p = Paprika(con)
    if not p.configured:
        sys.exit("No Paprika credentials: use the Connect form in the app, or put PAPRIKA_EMAIL / PAPRIKA_PASSWORD in the file LARDER_PAPRIKA_ENV points to")
    for path in PATHS:
        try:
            res = p.get(path)
        except PaprikaError as e:
            print(f"{path:34} ✗ {e}")
            continue
        if isinstance(res, list):
            fields = sorted(res[0].keys()) if res and isinstance(res[0], dict) else []
            print(f"{path:34} ✓ {len(res)} items  fields={fields}")
        elif isinstance(res, dict):
            print(f"{path:34} ✓ object keys={sorted(res.keys())}")
        else:
            print(f"{path:34} ✓ {type(res).__name__}")


if __name__ == "__main__":
    main()
