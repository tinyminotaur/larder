"""Todoist grocery-list sync — the regenerative loop.

  reconcile():  open grocery tasks that name a pantry ingredient are tracked as "on the list";
                a tracked task that gets COMPLETED (by the user at the store, or anyone sharing the list) restocks
                that ingredient to `have`; one that is DELETED just drops off. Tasks that match no ingredient
                (errands, "chicken nuggets") are ignored — Todoist never creates pantry ingredients.
  set_status(): a pantry status change (never adds to a list).

Larder never completes or deletes Todoist tasks: the list is shared and is what the user walks the store with.
"""
import json
import logging
import time
from datetime import datetime, timedelta, timezone

import httpx

from . import config, db
from .pantry import add_alias, find_ingredient, on_list_ids
from .parse import todoist_key

log = logging.getLogger("larder.todoist")
API = "https://api.todoist.com/api/v1"


class Todoist:
    def __init__(self, token: str | None = None, project_id: str | None = None, http: httpx.Client | None = None):
        self.token = token or config.env("TODOIST_API_TOKEN")
        self.project_id = project_id or config.TODOIST_PROJECT_ID
        self.http = http or httpx.Client(timeout=20)

    def _h(self):
        if not self.token:
            raise RuntimeError("Todoist isn't connected (TODOIST_API_TOKEN is not set)")
        return {"Authorization": f"Bearer {self.token}"}

    def _paged(self, path: str, params: dict) -> list[dict]:
        out, cursor = [], None
        for _ in range(20):
            p = dict(params, limit=200, **({"cursor": cursor} if cursor else {}))
            r = self.http.get(f"{API}{path}", params=p, headers=self._h())
            r.raise_for_status()
            j = r.json()
            items = j.get("results", j.get("items", [])) if isinstance(j, dict) else j
            out.extend(items)
            cursor = j.get("next_cursor") if isinstance(j, dict) else None
            if not cursor:
                break
        return out

    def _need_project(self):
        if not self.project_id:
            raise RuntimeError("LARDER_TODOIST_PROJECT is not set: Larder won't guess which Todoist project is your grocery list")

    def open_tasks(self) -> list[dict]:
        self._need_project()
        return self._paged("/tasks", {"project_id": self.project_id})

    def sections(self) -> list[dict]:
        self._need_project()
        return self._paged("/sections", {"project_id": self.project_id})

    def completed_ids(self, since: datetime) -> set[str]:
        until = datetime.now(timezone.utc) + timedelta(minutes=5)
        try:
            items = self._paged("/tasks/completed/by_completion_date", {
                "project_id": self.project_id,
                "since": since.strftime("%Y-%m-%dT%H:%M:%SZ"), "until": until.strftime("%Y-%m-%dT%H:%M:%SZ")})
        except httpx.HTTPError as e:
            log.warning("completed lookup failed: %s", e)
            return set()
        return {str(t.get("id") or t.get("task_id")) for t in items}

    def task(self, task_id: str) -> dict | None:
        r = self.http.get(f"{API}/tasks/{task_id}", headers=self._h())
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()

    def create_task(self, content: str, project_id: str | None = None, parent_id: str | None = None,
                    due_string: str | None = None, description: str = "") -> dict:
        """A task outside the grocery project (e.g. the pantry-check task in the Inbox), optionally a subtask."""
        body = {"content": content, "description": description}
        if project_id:
            body["project_id"] = project_id
        if parent_id:
            body["parent_id"] = parent_id
        if due_string:
            body["due_string"] = due_string
        r = self.http.post(f"{API}/tasks", json=body, headers=self._h())
        r.raise_for_status()
        return r.json()

    def create(self, content: str, section_id: str | None, description: str = "") -> dict:
        body = {"content": content, "project_id": self.project_id, "description": description}
        if section_id:
            body["section_id"] = section_id
        r = self.http.post(f"{API}/tasks", json=body, headers=self._h())
        r.raise_for_status()
        return r.json()


def _restock(con, ing_id: int) -> None:
    still_open = con.execute("SELECT 1 FROM list_items WHERE ingredient_id=? AND state='open'", (ing_id,)).fetchone()
    if not still_open:
        con.execute("UPDATE ingredients SET status='have', updated_at=?, decayed=NULL, decayed_from=NULL WHERE id=?", (time.time(), ing_id))


def reconcile(con, client: Todoist | None = None) -> dict:
    client = client or Todoist()
    now = time.time()
    open_tasks = client.open_tasks()
    open_ids = {str(t["id"]) for t in open_tasks}
    tracked = {r["task_id"]: dict(r) for r in con.execute("SELECT * FROM list_items WHERE state='open'")}
    matched = 0
    for t in open_tasks:
        tid = str(t["id"])
        if tid in tracked:
            con.execute("UPDATE list_items SET seen_at=?, content=? WHERE task_id=?", (now, t["content"], tid))
            ing_id = tracked[tid]["ingredient_id"]
        else:
            known = con.execute("SELECT state FROM list_items WHERE task_id=?", (tid,)).fetchone()
            ing = find_ingredient(con, todoist_key(t["content"]))
            if not ing:
                continue
            ing_id = ing["id"]
            if known:   # reopened (uncompleted) in Todoist
                con.execute("UPDATE list_items SET state='open', seen_at=?, closed_at=NULL WHERE task_id=?", (now, tid))
            else:
                con.execute("INSERT INTO list_items(task_id,ingredient_id,content,seen_at) VALUES(?,?,?,?)",
                            (tid, ing_id, t["content"], now))
                add_alias(con, ing_id, todoist_key(t["content"]))
            matched += 1
        if t.get("section_id") and ing_id:
            con.execute("UPDATE ingredients SET section_id=? WHERE id=?", (t["section_id"], ing_id))

    vanished = [r for tid, r in tracked.items() if tid not in open_ids]
    done = gone = 0
    if vanished:
        oldest = min((r["seen_at"] or now) for r in vanished)
        completed = client.completed_ids(datetime.fromtimestamp(oldest - 86400, timezone.utc))
        for r in vanished:
            tid = r["task_id"]
            is_done = tid in completed
            if not is_done:
                try:
                    t = client.task(tid)
                except httpx.HTTPError:
                    continue                      # unsure: look again next poll, never guess "bought"
                is_done = bool(t and t.get("checked") and not t.get("is_deleted"))
            state = "done" if is_done else "gone"
            con.execute("UPDATE list_items SET state=?, closed_at=? WHERE task_id=?", (state, now, tid))
            if is_done and r["ingredient_id"]:
                _restock(con, r["ingredient_id"])
                done += 1
            else:
                gone += 1
    db.kv_set(con, "todoist_synced_at", str(now))
    if done or gone:
        db.log_event(con, "todoist_reconcile", json.dumps({"bought": done, "removed": gone}))
    con.commit()
    return {"open": len(open_tasks), "matched_new": matched, "bought": done, "removed": gone}


def default_section(con, client) -> str | None:
    """The 'Shopping' section (the project also has 'Errands'). Cached; refreshed if it disappears."""
    sid = db.kv_get(con, "todoist_shopping_section")
    if sid:
        return sid
    try:
        secs = client.sections()
    except Exception:
        return None
    sid = next((s["id"] for s in secs if s.get("name", "").strip().lower() in ("shopping", "groceries", "grocery")), None)
    if sid:
        db.kv_set(con, "todoist_shopping_section", sid)
    return sid


def set_status(con, ing_id: int, status: str) -> dict:
    """Record a pantry change. Nothing here touches any shopping list: staples show in Restock and the user adds them on purpose."""
    con.execute("UPDATE ingredients SET status=?, updated_at=?, decayed=NULL, decayed_from=NULL WHERE id=?", (status, time.time(), ing_id))
    db.log_event(con, "status", json.dumps({"id": ing_id, "status": status}))
    con.commit()
    return {"added": []}
