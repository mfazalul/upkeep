"""Upkeep's Home Assistant entry points."""

DOMAIN = "upkeep"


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
