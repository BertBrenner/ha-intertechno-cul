"""Gateway diagnostics."""
from homeassistant.components.sensor import SensorEntity
from homeassistant.const import EntityCategory
from homeassistant.helpers.device_registry import DeviceInfo
from .const import DOMAIN


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([GatewaySensor(entry, key) for key in ("firmware", "received", "discovered", "last_transmission")])


class GatewaySensor(SensorEntity):
    _attr_should_poll = False
    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry, key):
        self.hub, self.key = entry.runtime_data, key
        self._attr_unique_id = f"{entry.entry_id}:{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name=entry.title,
            manufacturer="CUL / culfw", model="TCP gateway",
        )

    @property
    def available(self):
        return self.key == "last_transmission" or self.hub.client.connected

    @property
    def native_value(self):
        if self.key == "firmware":
            return self.hub.client.firmware
        if self.key == "received":
            return self.hub.received
        if self.key == "last_transmission":
            return self.hub.client.last_tx_result
        return len(self.hub.discovered)

    @property
    def extra_state_attributes(self):
        if self.key == "last_transmission":
            client = self.hub.client
            return {"command": client.last_tx_command, "response": client.last_tx_response}
        return None

    async def async_added_to_hass(self):
        self.async_on_remove(self.hub.subscribe(self.async_write_ha_state))
