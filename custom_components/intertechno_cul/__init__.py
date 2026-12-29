"""Intertechno via CUL."""
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady

from .const import (
    CONF_DEVICES, CONF_RX_DIAGNOSTICS, CONF_SYNC_INTERVAL, CONF_SYNC_MODE,
    DEFAULT_RX_DIAGNOSTICS, DEFAULT_SYNC_INTERVAL, DEFAULT_SYNC_MODE,
)
from .hub import Hub

PLATFORMS = [Platform.SWITCH, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry[Hub]) -> bool:
    hub = Hub(entry.data[CONF_HOST], entry.data[CONF_PORT],
              entry.options.get(CONF_DEVICES, {}),
              rx_diagnostics=entry.options.get(CONF_RX_DIAGNOSTICS, DEFAULT_RX_DIAGNOSTICS))
    entry.runtime_data = hub
    try:
        await hub.client.start()
    except (OSError, TimeoutError, ValueError) as err:
        raise ConfigEntryNotReady("Cannot connect to CUL") from err
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except BaseException:
        await hub.client.stop()
        raise
    hub.start_sync(
        entry.options.get(CONF_SYNC_MODE, DEFAULT_SYNC_MODE),
        entry.options.get(CONF_SYNC_INTERVAL, DEFAULT_SYNC_INTERVAL),
    )
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: ConfigEntry):
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry[Hub]) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.stop_sync()
    await entry.runtime_data.client.stop()
    return True
