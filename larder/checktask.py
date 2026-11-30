"""The "check pantry for items" Todoist task: one task due today, every item marked Check as a subtask.

Created only when the user asks. It goes to the Todoist Inbox (or LARDER_CHECK_PROJECT), never the shared grocery project: Larder tracks
tasks in the grocery project as shopping items, so a "Garlic" subtask there would look like something to buy and completing it would
wrongly mark garlic as in stock. Completing a subtask in Todoist means "I looked", not "I have it", so Larder does not read it back;
The user sets Have / Low / Out in Larder, which takes the item off the Check list.

Pressing the button again the same day adds only the items marked Check since, to the same task, if it is still open.
"""
import json
import time
from datetime import date

from . import config, db
from .categorize import CATEGORIES

TITLE = "check pantry for items"


def items(con) -> list[dict]:
    """Everything marked Check, in store-section order so the walk through the cupboards makes sense."""
    order = {c: i for i, c in enumerate(CATEGORIES)}
    rows = [{"id": r["id"], "name": r["name"], "category": r["category"] or "Other"}
            for r in con.execute("SELECT id, name, category FROM ingredients WHERE status='check' AND basic=0")]
    rows.sort(key=lambda r: (order.get(r["category"], 99), r["name"]))
    return rows


def _state(con) -> dict:
    try:
        return json.loads(db.kv_get(con, "check_task") or "{}")
    except ValueError:
        return {}


def today_status(con) -> dict:
    """What the UI needs: is there already a task for today, and which items are in it."""
    s = _state(con)
    if s.get("date") != date.today().isoformat():
        return {"n": 0, "ids": []}
    return {"n": len(s.get("subs", {})), "ids": [int(i) for i in s.get("subs", {})]}


def create(con, client=None) -> dict:
    from . import todoist
    rows = items(con)
    if not rows:
        return {"created": False, "added": [], "empty": True}
    client = client or todoist.Todoist()
    today = date.today().isoformat()
    state = _state(con)
    parent, created = None, False
    if state.get("task_id") and state.get("date") == today:
        t = client.task(state["task_id"])
        if t and not t.get("checked") and not t.get("is_deleted"):
            parent = state["task_id"]
    if parent is None:
        t = client.create_task(TITLE, project_id=config.env("LARDER_CHECK_PROJECT") or None, due_string="today")
        parent, created = str(t["id"]), True
        state = {"task_id": parent, "date": today, "subs": {}}
        db.kv_set(con, "check_task", json.dumps(state))
        con.commit()
    added = []
    for r in rows:
        if str(r["id"]) in state["subs"]:
            continue
        st = client.create_task(r["name"][:1].upper() + r["name"][1:], parent_id=parent)
        state["subs"][str(r["id"])] = str(st["id"])
        db.kv_set(con, "check_task", json.dumps(state))
        con.commit()                                      # one at a time: a failure midway keeps what already went
        added.append(r["name"])
    db.log_event(con, "check_task", json.dumps({"created": created, "added": added, "ts": time.time()}))
    con.commit()
    return {"created": created, "added": added, "empty": False}
