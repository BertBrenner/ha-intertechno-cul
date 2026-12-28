"""Switches with assumed states; the RF devices do not acknowledge commands."""
from dataclasses import dataclass

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity
from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    hub = entry.runtime_data
    async_add_entities([IntertechnoSwitch(entry, key, name)
                        for key, name in hub.devices.items()])


@dataclass(frozen=True)
class AssumedSwitchData(ExtraStoredData):
    """Persist the assumed state even when the entity is unavailable."""
    assumed_on: bool | None

    def as_dict(self):
        return {"assumed_on": self.assumed_on}


class IntertechnoSwitch(SwitchEntity, RestoreEntity):
    _attr_should_poll = False
    _attr_assumed_state = True
    _attr_has_entity_name = True
    _attr_name = None

    def __init__(self, entry, key, name):
        self.hub, self.key = entry.runtime_data, key
        self._attr_unique_id = f"{entry.entry_id}:{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._attr_unique_id)},
            name=name, manufacturer="Intertechno compatible",
            model="433 MHz switch",
            via_device=(DOMAIN, entry.entry_id),
        )

    @property
    def available(self):
        return self.hub.client.connected

    @property
    def is_on(self):
        return self.hub.states.get(self.key)

    @property
    def extra_state_attributes(self):
        value = self.hub.rssi.get(self.key)
        return {"last_rssi_dbm": value} if value is not None else {}

    @property
    def extra_restore_state_data(self):
        return AssumedSwitchData(self.is_on)

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        extra = await self.async_get_last_extra_data()
        if extra is not None:
            saved = extra.as_dict().get("assumed_on")
        else:
            last = await self.async_get_last_state()
            saved = None
            if last is not None and last.state in (STATE_ON, STATE_OFF):
                saved = last.state == STATE_ON
        # A live remote telegram received during setup takes precedence.
        self.hub.restore_state(self.key, saved)
        self.async_on_remove(self.hub.subscribe(self.async_write_ha_state))

    async def _send(self, on):
        try:
            await self.hub.send(self.key, on)
        except (OSError, TimeoutError) as err:
            raise HomeAssistantError(f"Could not confirm Intertechno send command: {err}") from err

    async def async_turn_on(self, **kwargs):
        await self._send(True)

    async def async_turn_off(self, **kwargs):
        await self._send(False)
