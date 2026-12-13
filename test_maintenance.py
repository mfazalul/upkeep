import tempfile
import unittest
from datetime import date
from pathlib import Path

from custom_components.upkeep.maintenance import Invalid, Store


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "test.sqlite3"
        self.store = Store(self.path)
        self.today = date(2026, 12, 11)

    def task(self, task_id, today=None):
        return next(task for task in self.store.snapshot(today or self.today)["tasks"] if task["id"] == task_id)

    def test_seeded_records_are_persistent_and_unscheduled(self):
        self.assertEqual(len(Store(self.path).snapshot(self.today)["assets"]), 2)
        self.assertEqual([task["status"] for task in self.store.snapshot(self.today)["tasks"]],
                         ["unscheduled", "unscheduled"])

    def test_month_end_and_backdated_completion(self):
        task_id = self.store.save_task({
            "title": "Filter", "mode": "interval", "interval_value": 1,
            "interval_unit": "months", "first_due": "2026-01-31",
        }, self.today)
        self.store.complete(task_id, {"completed_on": "2026-01-31"}, self.today)
        self.store.complete(task_id, {"completed_on": "2026-01-05"}, self.today)
        task = self.task(task_id, date(2026, 2, 28))
        self.assertEqual((task["next_due"], task["status"], task["last_done"]),
                         ("2026-02-28", "today", "2026-01-31"))
        self.assertEqual(self.task(task_id, date(2026, 3, 1))["status"], "overdue")

    def test_annual_missed_date_survives_new_year_and_late_completion(self):
        data = {"title": "Winterize taps", "mode": "annual", "annual_month": 11, "annual_day": 15}
        task_id = self.store.save_task(data, date(2026, 10, 1))
        later = date(2027, 1, 10)
        self.store.save_task(data, later, task_id)
        self.assertEqual((self.task(task_id, later)["next_due"], self.task(task_id, later)["status"]),
                         ("2026-11-15", "overdue"))
        self.store.complete(task_id, {"completed_on": later.isoformat()}, later)
        self.assertEqual(self.task(task_id, later)["next_due"], "2027-11-15")

    def test_early_completion_of_january_date_advances_a_year(self):
        task_id = self.store.save_task({
            "title": "Check alarms", "mode": "annual", "annual_month": 1, "annual_day": 5,
        }, self.today)
        self.store.complete(task_id, {"completed_on": "2026-12-11"}, self.today)
        self.assertEqual(self.task(task_id)["next_due"], "2028-01-05")

    def test_vehicle_is_due_when_either_limit_passes(self):
        asset_id = self.store.save_asset({"kind": "vehicle", "name": "Car", "odometer": 80401})
        task_id = self.store.save_task({
            "title": "Rotate tires", "mode": "interval", "asset_id": asset_id,
            "interval_value": 6, "interval_unit": "months", "first_due": "2027-03-01",
            "distance": 8000, "first_due_km": 80000,
        }, self.today)
        self.assertEqual((self.task(task_id)["status"], self.task(task_id)["km_left"]), ("overdue", -401))
        with self.assertRaises(Invalid):
            self.store.complete(task_id, {"completed_on": self.today.isoformat()}, self.today)
        self.store.complete(task_id, {"completed_on": self.today.isoformat(), "odometer": 80420}, self.today)
        snapshot = self.store.snapshot(self.today)
        car = next(asset for asset in snapshot["assets"] if asset["id"] == asset_id)
        self.assertEqual(car["odometer"], 80420)
        self.assertEqual(self.task(task_id)["next_due_km"], 88420)
        self.assertEqual(self.task(task_id)["next_due"], "2027-06-11")
        self.store.set_archived("assets", asset_id, {"archived": True})
        self.assertEqual(self.task(task_id)["status"], "archived")
        self.store.set_archived("assets", asset_id, {"archived": False})
        self.assertEqual(self.task(task_id)["status"], "scheduled")

    def test_repeated_completion_of_same_checklist_item_is_rejected(self):
        task_id = self.store.save_task({
            "title": "Filter", "mode": "interval", "interval_value": 1,
            "interval_unit": "months",
        }, self.today)
        data = {"completed_on": self.today.isoformat(), "expected_completion_id": 0}
        self.store.complete(task_id, data, self.today)
        with self.assertRaises(Invalid):
            self.store.complete(task_id, data, self.today)
        self.assertEqual(len(self.store.snapshot(self.today)["history"]), 1)

    def test_one_time_completion_is_recorded_only_once(self):
        task_id = self.store.save_task({"title": "Replace alarm", "mode": "once"}, self.today)
        data = {"completed_on": self.today.isoformat()}
        self.store.complete(task_id, data, self.today)
        with self.assertRaises(Invalid):
            self.store.complete(task_id, data, self.today)
        self.assertEqual(self.task(task_id)["status"], "complete")
        self.assertEqual(len(self.store.snapshot(self.today)["history"]), 1)


if __name__ == "__main__":
    unittest.main()
