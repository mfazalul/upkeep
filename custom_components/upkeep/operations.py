"""Shared Upkeep request routes for the local store and the server."""

import re

from .maintenance import CATALOG


RECORD = re.compile(r"/api/(assets|tasks)/([1-9][0-9]{0,17})(?:/(archive|complete))?")


def allowed(method, path):
    if method == "GET":
        return path in ("/api/data", "/api/catalog", "/api/reminders")
    if method == "POST" and path in ("/api/assets", "/api/tasks"):
        return True
    match = RECORD.fullmatch(path)
    if match is None:
        return False
    table, _, action = match.groups()
    return (
        (method == "PATCH" and action is None)
        or (method == "POST" and action == "archive")
        or (method == "POST" and action == "complete" and table == "tasks")
    )


def overdue(store, today):
    data = store.snapshot(today)
    assets = {asset["id"]: asset["name"] for asset in data["assets"]}
    return {"overdue": [
        {
            "title": task["title"],
            "asset": assets.get(task["asset_id"], ""),
            "days_overdue": max(0, -(task["days_left"] or 0)),
            "km_overdue": max(0, -(task["km_left"] or 0)),
        }
        for task in data["tasks"] if task["status"] == "overdue"
    ]}


def dispatch(store, today, method, path, data=None):
    if not allowed(method, path):
        raise LookupError("Action not found.")
    if method == "GET":
        if path == "/api/data":
            return store.snapshot(today)
        if path == "/api/catalog":
            return CATALOG
        return overdue(store, today)
    if path == "/api/assets":
        return {"id": store.save_asset(data)}
    if path == "/api/tasks":
        return {"id": store.save_task(data, today)}

    table, value, action = RECORD.fullmatch(path).groups()
    item_id = int(value)
    if method == "PATCH":
        if table == "assets":
            store.save_asset(data, item_id)
        else:
            store.save_task(data, today, item_id)
    elif action == "archive":
        store.set_archived(table, item_id, data)
    else:
        item_id = store.complete(item_id, data, today)
    return {"id": item_id}
