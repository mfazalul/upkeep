"""Home Assistant panel, authenticated commands, and reminder action."""

import json
import logging
from pathlib import Path

import voluptuous as vol
from aiohttp import web

from homeassistant import config_entries
from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import HomeAssistantView
from homeassistant.const import Platform
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from . import DOMAIN
from .backend import BackendError, ConnectedBackend, LocalBackend
from .coordinator import UpkeepCoordinator
from .operations import allowed
from .reminders import install_reminder


_LOGGER = logging.getLogger(__name__)
PLATFORMS = (Platform.SENSOR, Platform.TODO)


PANEL_URL = "/api/upkeep_panel"
ASSETS = Path(__file__).with_name("frontend")
FILES = {"app.js", "favicon.svg", "index.html", "panel.js", "styles.css"}


class PanelAssets(HomeAssistantView):
    """Serve the view and its scripts without exposing any Upkeep records."""

    url = PANEL_URL + "/{filename}"
    name = "upkeep:panel"
    requires_auth = False

    async def get(self, request, filename):
        if filename not in FILES:
            raise web.HTTPNotFound()
        return web.FileResponse(ASSETS / filename, headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "SAMEORIGIN",
            "Content-Security-Policy": (
                "default-src 'self'; connect-src 'none'; object-src 'none'; "
                "base-uri 'none'; frame-ancestors 'self'; form-action 'none'"
            ),
        })


@websocket_api.websocket_command({
    vol.Required("type"): "upkeep/request",
    vol.Required("method"): vol.In(("GET", "POST", "PATCH")),
    vol.Required("path"): vol.All(str, vol.Length(max=100)),
    vol.Optional("data"): dict,
})
@websocket_api.require_admin
@websocket_api.async_response
async def request_record(hass, connection, message):
    method, path, data = message["method"], message["path"], message.get("data")
    if path == "/api/reminders" or not allowed(method, path):
        connection.send_error(message["id"], "not_found", "Action not found.")
        return
    if method != "GET" and (data is None or len(json.dumps(data)) > 32_768):
        connection.send_error(message["id"], "invalid", "Request data is invalid.")
        return
    try:
        coordinator = hass.data[DOMAIN].get("coordinator")
        if coordinator is None:
            raise BackendError("unavailable", "Connect Upkeep in Devices & services first.")
        if method == "GET":
            result = await coordinator.backend.request(method, path, data)
        else:
            async with coordinator.write_lock:
                result = await coordinator.backend.request(method, path, data)
                await coordinator.async_refresh()
    except BackendError as exc:
        connection.send_error(message["id"], exc.code, str(exc))
    else:
        connection.send_result(message["id"], result)


async def setup(hass, config):
    hass.data[DOMAIN] = {}
    hass.http.register_view(PanelAssets)
    websocket_api.async_register_command(hass, request_record)

    async def get_overdue(call):
        if call.context.user_id is not None:
            user = await hass.auth.async_get_user(call.context.user_id)
            if user is None or not user.is_admin:
                raise HomeAssistantError("An administrator account is required.")
        coordinator = hass.data[DOMAIN].get("coordinator")
        if coordinator is None:
            raise HomeAssistantError("Connect Upkeep in Devices & services first.")
        try:
            return await coordinator.backend.request("GET", "/api/reminders")
        except BackendError as exc:
            raise HomeAssistantError(str(exc)) from exc

    hass.services.async_register(DOMAIN, "get_overdue", get_overdue, supports_response=SupportsResponse.ONLY)
    if DOMAIN in config and not hass.config_entries.async_entries(DOMAIN):
        hass.async_create_task(hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_IMPORT}, data=config[DOMAIN],
        ))
    return True


async def setup_entry(hass, entry):
    if entry.data["mode"] == "server":
        backend = ConnectedBackend(async_get_clientsession(hass), entry.data["url"], entry.data["token"])
    else:
        backend = await hass.async_add_executor_job(LocalBackend, hass, dt_util.now)
    coordinator = UpkeepCoordinator(hass, entry, backend, _LOGGER)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    hass.data[DOMAIN]["coordinator"] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(config_changed))
    install_reminder(hass, entry, backend, _LOGGER)
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=DOMAIN,
        webcomponent_name="upkeep-sidebar-panel",
        sidebar_title="Upkeep",
        sidebar_icon="mdi:clipboard-check-outline",
        module_url=PANEL_URL + "/panel.js?v=0.3.1",
        require_admin=True,
    )
    return True


async def config_changed(hass, entry):
    await hass.config_entries.async_reload(entry.entry_id)


async def unload_entry(hass, entry):
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    frontend.async_remove_panel(hass, DOMAIN)
    hass.data[DOMAIN].pop("coordinator", None)
    return True
