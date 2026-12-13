"""Configure local storage or connect to an existing Upkeep server."""

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict, SelectSelector, SelectSelectorConfig, TextSelector,
    TextSelectorConfig, TextSelectorType, TimeSelector,
)

from . import DOMAIN
from .backend import BackendError, ConnectedBackend, server_url
from .reminders import mobile_actions


MODES = {"local": "Store in Home Assistant", "server": "Connect to an existing Upkeep server"}


def reminder_schema(hass, saved=None):
    saved = saved or {}
    targets = sorted(set(mobile_actions(hass)) | set(saved.get("notify_targets", ())))
    fields = {}
    if targets:
        fields[vol.Optional("notify_targets", default=saved.get("notify_targets", []))] = SelectSelector(
            SelectSelectorConfig(multiple=True, options=[
                SelectOptionDict(value=target, label=target.removeprefix("mobile_app_").replace("_", " "))
                for target in targets
            ]),
        )
    fields[vol.Required("reminder_time", default=saved.get("reminder_time", "09:00:00"))] = TimeSelector()
    return vol.Schema(fields)


class UpkeepOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)
        return self.async_show_form(step_id="init", data_schema=reminder_schema(self.hass, self.config_entry.options))


class UpkeepConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return UpkeepOptionsFlow()

    async def async_step_user(self, user_input=None):
        if self._async_current_entries():
            return self.async_abort(reason="already_configured")
        if user_input is not None:
            if user_input["mode"] == "local":
                self.storage = {"mode": "local"}
                return await self.async_step_reminders()
            return await self.async_step_server()
        return self.async_show_form(
            step_id="user", data_schema=vol.Schema({vol.Required("mode", default="local"): vol.In(MODES)}),
        )

    async def validate_server(self, values):
        try:
            url = server_url(values["url"])
        except (TypeError, ValueError):
            return None, {"url": "invalid_url"}
        token = values["token"].strip()
        if not token or not token.isascii() or any(character.isspace() for character in token):
            return None, {"token": "invalid_auth"}
        backend = ConnectedBackend(async_get_clientsession(self.hass), url, token)
        try:
            document = await backend.request("GET", "/api/reminders")
            if not (isinstance(document, dict) and isinstance(document.get("overdue"), list)):
                return None, {"base": "cannot_connect"}
        except BackendError as exc:
            return None, {"base": "invalid_auth" if exc.code == "invalid_auth" else "cannot_connect"}
        return {"mode": "server", "url": url, "token": token}, {}

    async def async_step_server(self, user_input=None):
        errors = {}
        if user_input is not None:
            result, errors = await self.validate_server(user_input)
            if result is not None:
                if self.source == "reconfigure":
                    return self.async_update_reload_and_abort(self._get_reconfigure_entry(), data=result)
                self.storage = result
                return await self.async_step_reminders()
        config_entry = self._get_reconfigure_entry() if self.source == "reconfigure" else None
        current_url = config_entry.data["url"] if config_entry else "http://127.0.0.1:8765"
        return self.async_show_form(
            step_id="server",
            data_schema=vol.Schema({
                vol.Required("url", default=(user_input or {}).get("url", current_url)): str,
                vol.Required("token"): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
            }),
            errors=errors,
        )

    async def async_step_reminders(self, user_input=None):
        if user_input is not None:
            if self._async_current_entries():
                return self.async_abort(reason="already_configured")
            return self.async_create_entry(title="Upkeep", data=self.storage, options=user_input)
        return self.async_show_form(step_id="reminders", data_schema=reminder_schema(self.hass))

    async def async_step_reconfigure(self, user_input=None):
        if self._get_reconfigure_entry().data["mode"] != "server":
            return self.async_abort(reason="local_cannot_reconfigure")
        return await self.async_step_server(user_input)

    async def async_step_import(self, user_input=None):
        if self._async_current_entries():
            return self.async_abort(reason="already_configured")
        if not isinstance(user_input, dict) or not all(
            isinstance(user_input.get(key), str) for key in ("url", "token")
        ):
            return self.async_abort(reason="invalid_yaml")
        result, _ = await self.validate_server(user_input)
        if result is None:
            return self.async_abort(reason="cannot_connect")
        return self.async_create_entry(title="Upkeep", data=result)
