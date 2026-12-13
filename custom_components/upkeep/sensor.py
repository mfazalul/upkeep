"""Expose the number of overdue maintenance tasks."""

from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([OverdueSensor(entry.runtime_data, entry.entry_id)])


class OverdueSensor(CoordinatorEntity, SensorEntity):
    _attr_name = "Upkeep overdue tasks"
    _attr_icon = "mdi:clipboard-alert-outline"

    def __init__(self, coordinator, entry_id):
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_overdue"

    @property
    def native_value(self):
        return sum(task["status"] == "overdue" for task in self.coordinator.data["tasks"])
