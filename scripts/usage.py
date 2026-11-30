"""What actually gets used in Larder, and what broke. `python scripts/usage.py [days]`"""
import json, sys, time
from collections import Counter
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from larder import db  # noqa: E402

days = float(sys.argv[1]) if len(sys.argv) > 1 else 14
con = db.connect()
rows = con.execute("SELECT ts, kind, data FROM events WHERE ts>? ORDER BY ts", (time.time() - days * 86400,)).fetchall()
print(f"{len(rows)} events in the last {days:g} days")
for k, n in Counter(r["kind"] for r in rows).most_common():
    print(f"  {n:5} {k}")
print("\nFeedback:")
for r in rows:
    if r["kind"] == "ui:feedback":
        print(f"  {time.strftime('%m-%d %H:%M', time.localtime(r['ts']))}  {r['data']}")
print("\nIngredient lines you had to fix by hand (parser misses):")
for r in rows:
    if r["kind"] == "fix_line":
        print("  ", r["data"])
print("\nMost-opened recipes:")
opens = Counter(r["data"] for r in rows if r["kind"] == "open_recipe")
for uid, n in opens.most_common(5):
    nm = con.execute("SELECT name FROM recipes WHERE uid=?", (uid,)).fetchone()
    print(f"  {n:3} {nm['name'] if nm else uid}")
print("\nCards never opened:",
      con.execute("SELECT COUNT(*) FROM recipes WHERE hidden=0").fetchone()[0] - len(opens), "recipes")
