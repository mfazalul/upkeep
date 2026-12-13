"""Share Upkeep snapshots with native Home Assistant entities."""

from asyncio import Lock
from datetime import timedelta

from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .backend import BackendError


class UpkeepCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry, backend, logger):
        super().__init__(
            hass, logger, name="Upkeep", config_entry=entry, update_interval=timedelta(minutes=1),
        )
        self.backend = backend
        self.write_lock = Lock()

    async def _async_update_data(self):
        try:
            return await self.backend.request("GET", "/api/data")
        except BackendError as exc:
            raise UpdateFailed(str(exc)) from exc


def completion_ids(snapshot):
    latest = {}
    for completion in snapshot["history"]:
        latest.setdefault(completion["task_id"], completion["id"])
    return latest


def item_uid(task, latest):
    return f"{task['id']}:{latest.get(task['id'], 0)}"
