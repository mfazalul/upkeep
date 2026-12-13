"""Upkeep's Home Assistant entry points."""

DOMAIN = "upkeep"


def _validate_config(config):
    # The standalone app imports the storage package without Home Assistant.
    import voluptuous as vol

    connection = vol.Schema({vol.Required("url"): str, vol.Required("token"): str})
    return vol.Schema({vol.Optional(DOMAIN): connection}, extra=vol.ALLOW_EXTRA)(config)


CONFIG_SCHEMA = _validate_config


async def async_setup(hass, config):
    """Register the panel assets and load any YAML connection."""
    from .integration import setup

    return await setup(hass, config)


async def async_setup_entry(hass, entry):
    """Start an Upkeep connection."""
    from .integration import setup_entry

    return await setup_entry(hass, entry)


async def async_unload_entry(hass, entry):
    """Remove the sidebar panel."""
    from .integration import unload_entry

    return await unload_entry(hass, entry)
