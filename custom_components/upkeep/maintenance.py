"""Storage, validation, and scheduling for Upkeep."""

import calendar
import json
import sqlite3
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path


CATALOG = json.loads(Path(__file__).with_name("catalog.json").read_text())


class Invalid(ValueError):
    pass


SCHEMA = """
CREATE TABLE IF NOT EXISTS assets (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('home', 'vehicle')),
    name TEXT NOT NULL,
    brand TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    serial TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    year INTEGER,
    odometer INTEGER,
    notes TEXT NOT NULL DEFAULT '',
    archived INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY,
    asset_id INTEGER REFERENCES assets(id),
    title TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    mode TEXT NOT NULL CHECK (mode IN ('interval', 'annual', 'once')),
    interval_value INTEGER,
    interval_unit TEXT,
    first_due TEXT,
    annual_month INTEGER,
    annual_day INTEGER,
    distance INTEGER,
    first_due_km INTEGER,
    archived INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS completions (
    id INTEGER PRIMARY KEY,
    task_id INTEGER NOT NULL REFERENCES tasks(id),
    completed_on TEXT NOT NULL,
    odometer INTEGER,
    notes TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS completion_lookup
    ON completions(task_id, completed_on DESC, id DESC);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY);
"""


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript(SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            if db.execute("INSERT OR IGNORE INTO settings VALUES ('seeded')").rowcount:
                for name, title, notes in (
                    ("Furnace", "Replace furnace filter", "Record the filter size and part number in the equipment notes."),
                    ("Refrigerator", "Replace fridge water filter", "Record the replacement cartridge number in the equipment notes."),
                ):
                    asset_id = db.execute("INSERT INTO assets(kind,name) VALUES ('home',?)", (name,)).lastrowid
                    db.execute(
                        "INSERT INTO tasks(asset_id,title,notes,mode) VALUES (?,?,?,'interval')",
                        (asset_id, title, notes),
                    )

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    def snapshot(self, today):
        with self.connect() as db:
            db.execute("BEGIN")
            assets = [dict(row) for row in db.execute("SELECT * FROM assets ORDER BY name COLLATE NOCASE")]
            history = [dict(row) for row in db.execute(
                "SELECT * FROM completions ORDER BY completed_on DESC, id DESC"
            )]
            latest = {}
            for row in history:
                latest.setdefault(row["task_id"], row)
            by_id = {asset["id"]: asset for asset in assets}
            tasks = []
            for row in db.execute("SELECT * FROM tasks"):
                task = dict(row)
                asset = by_id.get(task["asset_id"])
                tasks.append({**task, **schedule(task, asset, latest.get(task["id"]), today)})
        priority = {"overdue": 0, "today": 1, "unscheduled": 2, "upcoming": 3, "scheduled": 4,
                    "complete": 5, "archived": 6}
        tasks.sort(key=lambda task: (priority[task["status"]], task["next_due"] or "9999",
                                     task["title"].casefold(), task["id"]))
        return {"today": today.isoformat(), "assets": assets, "tasks": tasks, "history": history}

    def save_asset(self, data, asset_id=None):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = find(db, "assets", asset_id) if asset_id is not None else None
            kind = existing["kind"] if existing else choice(data, "kind", ("home", "vehicle"))
            values = {
                "kind": kind,
                "name": string(data, "name", 100, required=True),
                "brand": string(data, "brand", 100),
                "model": string(data, "model", 100),
                "serial": string(data, "serial", 100),
                "location": string(data, "location", 100),
                "year": number(data, "year", 1886, 2200) if kind == "vehicle" else None,
                "odometer": number(data, "odometer", 0, 10_000_000) if kind == "vehicle" else None,
                "notes": string(data, "notes", 3000),
            }
            return save(db, "assets", values, asset_id)

    def save_task(self, data, today, task_id=None):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            existing = find(db, "tasks", task_id) if task_id is not None else None
            asset_id = number(data, "asset_id", 1, 2**63 - 1)
            asset = find(db, "assets", asset_id) if asset_id else None
            if asset and asset["archived"] and (not existing or asset_id != existing["asset_id"]):
                raise Invalid("Choose an active equipment or vehicle record.")
            if existing and asset_id != existing["asset_id"] and db.execute(
                "SELECT 1 FROM completions WHERE task_id=? LIMIT 1", (task_id,)
            ).fetchone():
                raise Invalid("This task has service history. Add a new task for a different vehicle or equipment.")
            mode = choice(data, "mode", ("interval", "annual", "once"))
            values = {
                "asset_id": asset_id,
                "title": string(data, "title", 140, required=True),
                "notes": string(data, "notes", 3000),
                "mode": mode,
                "interval_value": number(data, "interval_value", 1, 3650) if mode == "interval" else None,
                "interval_unit": choice(data, "interval_unit", ("days", "months")) if mode == "interval" else None,
                "first_due": day(data, "first_due") if mode != "annual" else None,
                "annual_month": number(data, "annual_month", 1, 12, required=True) if mode == "annual" else None,
                "annual_day": number(data, "annual_day", 1, 31, required=True) if mode == "annual" else None,
                "distance": None,
                "first_due_km": None,
            }
            if mode == "annual":
                month, day_of_month = values["annual_month"], values["annual_day"]
                if day_of_month > calendar.monthrange(2000, month)[1]:
                    raise Invalid("Choose a valid day for that month.")
                if existing and (existing["annual_month"], existing["annual_day"]) == (month, day_of_month):
                    values["first_due"] = existing["first_due"]
                else:
                    first = calendar_date(today.year, month, day_of_month)
                    if first < today:
                        first = calendar_date(today.year + 1, month, day_of_month)
                    values["first_due"] = first.isoformat()
            if asset and asset["kind"] == "vehicle" and mode != "annual":
                values["distance"] = number(data, "distance", 1, 1_000_000) if mode == "interval" else None
                values["first_due_km"] = number(data, "first_due_km", 0, 10_000_000)
            return save(db, "tasks", values, task_id)

    def set_archived(self, table, item_id, data):
        archived = data.get("archived")
        if not isinstance(archived, bool):
            raise Invalid("Choose whether to archive or restore this record.")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            find(db, table, item_id)
            db.execute(f"UPDATE {table} SET archived=? WHERE id=?", (archived, item_id))

    def complete(self, task_id, data, today):
        completed_on = day(data, "completed_on", required=True)
        if date.fromisoformat(completed_on) > today:
            raise Invalid("Completion date cannot be in the future.")
        notes = string(data, "notes", 3000)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            task = find(db, "tasks", task_id)
            asset = find(db, "assets", task["asset_id"]) if task["asset_id"] else None
            if task["archived"] or (asset and asset["archived"]):
                raise Invalid("Restore this task before recording service.")
            expected = number(data, "expected_completion_id", 0, 2**63 - 1)
            if expected is not None or task["mode"] == "once":
                latest = db.execute(
                    "SELECT id FROM completions WHERE task_id=? ORDER BY completed_on DESC, id DESC LIMIT 1",
                    (task_id,),
                ).fetchone()
                if task["mode"] == "once" and latest:
                    raise Invalid("This one-time task is already complete.")
                if expected is not None and expected != (latest["id"] if latest else 0):
                    raise Invalid("This task has changed. Refresh Upkeep to see its current schedule.")
            odometer = None
            if asset and asset["kind"] == "vehicle":
                odometer = number(data, "odometer", 0, 10_000_000, required=bool(task["distance"]))
                if odometer is not None and (asset["odometer"] is None or odometer > asset["odometer"]):
                    db.execute("UPDATE assets SET odometer=? WHERE id=?", (odometer, asset["id"]))
            return save(db, "completions", {
                "task_id": task_id, "completed_on": completed_on, "odometer": odometer, "notes": notes,
            })


def find(db, table, item_id):
    row = db.execute(f"SELECT * FROM {table} WHERE id=?", (item_id,)).fetchone()
    if row is None:
        raise LookupError("That record could not be found.")
    return row


def save(db, table, values, item_id=None):
    if item_id is None:
        columns = ", ".join(values)
        placeholders = ", ".join("?" for _ in values)
        return db.execute(
            f"INSERT INTO {table} ({columns}) VALUES ({placeholders})", tuple(values.values())
        ).lastrowid
    updates = ", ".join(f"{key}=?" for key in values)
    db.execute(f"UPDATE {table} SET {updates} WHERE id=?", (*values.values(), item_id))
    return item_id


def string(data, key, limit, required=False):
    value = data.get(key, "")
    if not isinstance(value, str) or len(value.strip()) > limit:
        raise Invalid(f"{label(key)} must be at most {limit} characters.")
    value = value.strip()
    if required and not value:
        raise Invalid(f"Enter {label(key).lower()}.")
    return value


def number(data, key, low, high, required=False):
    value = data.get(key)
    if value is None or value == "":
        if not required:
            return None
    elif type(value) is int and low <= value <= high:
        return value
    raise Invalid(f"{label(key)} must be a whole number from {low:,} to {high:,}.")


def day(data, key, required=False):
    value = string(data, key, 10, required)
    if not value:
        return None
    try:
        result = date.fromisoformat(value)
        if result.isoformat() == value and 1900 <= result.year <= 2200:
            return value
    except ValueError:
        pass
    raise Invalid(f"Choose a valid date for {label(key).lower()}.")


def choice(data, key, choices):
    value = data.get(key)
    if value not in choices:
        raise Invalid(f"Choose a valid {label(key).lower()}.")
    return value


def label(key):
    return {"first_due_km": "First due odometer", "distance": "Repeat distance"}.get(
        key, key.replace("_", " ").capitalize()
    )


def calendar_date(year, month, day_of_month):
    return date(year, month, min(day_of_month, calendar.monthrange(year, month)[1]))


def after(base, amount, unit):
    if unit == "days":
        return base + timedelta(days=amount)
    year, month = divmod(base.year * 12 + base.month - 1 + amount, 12)
    return calendar_date(year, month + 1, base.day)


def annual_due(month, day_of_month, first, last_done):
    if last_done is None:
        return first
    # A completion up to 30 days early counts toward the approaching occurrence.
    through = last_done + timedelta(days=30)
    occurrence = calendar_date(through.year, month, day_of_month)
    next_year = through.year + int(occurrence <= through)
    return max(first, calendar_date(next_year, month, day_of_month))


def schedule(task, asset, latest, today):
    last_done = date.fromisoformat(latest["completed_on"]) if latest else None
    due = date.fromisoformat(task["first_due"]) if task["first_due"] else None
    due_km = task["first_due_km"]
    if task["mode"] == "annual":
        due = annual_due(task["annual_month"], task["annual_day"], due, last_done)
    if task["mode"] == "interval" and latest:
        # Explicit first targets apply only until there is a completion.
        due = after(last_done, task["interval_value"], task["interval_unit"]) if task["interval_value"] else None
        due_km = (latest["odometer"] + task["distance"]
                  if task["distance"] and latest["odometer"] is not None else due_km)
    odometer = asset["odometer"] if asset else None
    days_left = (due - today).days if due else None
    km_left = due_km - odometer if due_km is not None and odometer is not None else None
    status = schedule_status(task, asset, latest, days_left, km_left)
    if task["mode"] == "once" and latest:
        due = due_km = days_left = km_left = None
    return {"status": status, "next_due": due.isoformat() if due else None, "next_due_km": due_km,
            "days_left": days_left, "km_left": km_left, "last_done": latest["completed_on"] if latest else None,
            "last_odometer": latest["odometer"] if latest else None}


def schedule_status(task, asset, latest, days_left, km_left):
    if task["archived"] or (asset and asset["archived"]):
        return "archived"
    if task["mode"] == "once" and latest:
        return "complete"
    if (days_left is not None and days_left < 0) or (km_left is not None and km_left < 0):
        return "overdue"
    if days_left == 0 or km_left == 0:
        return "today"
    if (days_left is not None and days_left <= 30) or (km_left is not None and km_left <= 500):
        return "upcoming"
    if days_left is not None or km_left is not None:
        return "scheduled"
    return "unscheduled"
