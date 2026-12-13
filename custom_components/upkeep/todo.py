"""Check off scheduled maintenance from Home Assistant's to-do lists."""

from datetime import date

from homeassistant.components.todo import TodoItem, TodoItemStatus, TodoListEntity, TodoListEntityFeature
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .backend import BackendError
from .coordinator import completion_ids, item_uid


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([UpkeepTodo(entry.runtime_data, entry.entry_id)])


def open_tasks(snapshot):
    return (task for task in snapshot["tasks"] if task["status"] not in ("archived", "complete"))


class UpkeepTodo(CoordinatorEntity, TodoListEntity):
    _attr_name = "Upkeep"
    _attr_icon = "mdi:clipboard-check-outline"
    _attr_supported_features = TodoListEntityFeature.UPDATE_TODO_ITEM

    def __init__(self, coordinator, entry_id):
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_todo"

    @property
    def todo_items(self):
        snapshot = self.coordinator.data
        latest = completion_ids(snapshot)
        return [
            TodoItem(
                summary=task["title"], uid=item_uid(task, latest),
                status=TodoItemStatus.NEEDS_ACTION,
                due=date.fromisoformat(task["next_due"]) if task["next_due"] else None,
            )
            for task in open_tasks(snapshot)
        ]

    async def async_update_todo_item(self, item):
        if item.status != TodoItemStatus.COMPLETED:
            raise HomeAssistantError("Use the Upkeep sidebar to edit maintenance tasks.")
        coordinator = self.coordinator
        async with coordinator.write_lock:
            try:
                snapshot = await coordinator.backend.request("GET", "/api/data")
                latest = completion_ids(snapshot)
                task = next((task for task in open_tasks(snapshot) if item_uid(task, latest) == item.uid), None)
                if task is None:
                    return  # A repeat request for the same occurrence has already been applied.
                if item.summary != task["title"]:
                    raise HomeAssistantError("Use the Upkeep sidebar to edit task names.")
                asset = next((asset for asset in snapshot["assets"] if asset["id"] == task["asset_id"]), None)
                if task["distance"] and (asset is None or asset["odometer"] is None):
                    raise HomeAssistantError("Enter the current odometer in the Upkeep sidebar first.")
                await coordinator.backend.request("POST", f"/api/tasks/{task['id']}/complete", {
                    "completed_on": snapshot["today"],
                    "odometer": asset["odometer"] if asset else None,
                    "expected_completion_id": latest.get(task["id"], 0),
                })
            except BackendError as exc:
                raise HomeAssistantError(str(exc)) from exc
            finally:
                await coordinator.async_refresh()
