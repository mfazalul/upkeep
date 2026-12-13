"""Send the daily overdue digest to selected Home Assistant phones."""

from datetime import time

from homeassistant.helpers.event import async_track_time_change

from .backend import BackendError


def mobile_actions(hass):
    return sorted(name for name in hass.services.async_services().get("notify", {})
                  if name.startswith("mobile_app_"))


def digest(items):
    lines = []
    for task in items:
        details = []
        if days := task["days_overdue"]:
            details.append(f"{days} day" if days == 1 else f"{days} days")
        if km := task["km_overdue"]:
            details.append(f"{km:,} km")
        subject = task["title"] + (f" ({task['asset']})" if task["asset"] else "")
        lines.append(f"{subject} · {', '.join(details)} overdue")
    if len(lines) > 10:
        return "\n".join(lines[:10] + [f"{len(lines) - 10} more in Upkeep"])
    return "\n".join(lines)


def install_reminder(hass, entry, backend, logger):
    targets = entry.options.get("notify_targets", ())
    if not targets:
        return
    reminder_time = time.fromisoformat(entry.options.get("reminder_time", "09:00:00"))

    async def send(_now):
        try:
            tasks = (await backend.request("GET", "/api/reminders"))["overdue"]
        except BackendError as exc:
            logger.warning("Could not check Upkeep for overdue maintenance: %s", exc)
            return
        if tasks:
            message = digest(tasks)
            for target in targets:
                if target not in mobile_actions(hass):
                    logger.warning("An Upkeep notification target is unavailable")
                    continue
                try:
                    await hass.services.async_call("notify", target, {
                        "title": "Overdue maintenance", "message": message,
                        "data": {"url": "/upkeep", "clickAction": "/upkeep"},
                    }, blocking=True)
                except Exception:  # A failure on one phone should not skip any other phone.
                    logger.warning("A phone did not accept the Upkeep reminder", exc_info=True)

    entry.async_on_unload(async_track_time_change(
        hass, send, hour=reminder_time.hour, minute=reminder_time.minute, second=reminder_time.second,
    ))
