"""Configure gateways and selectively adopt detected devices."""
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_NAME, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers.selector import SelectSelector, SelectSelectorConfig, SelectSelectorMode

from .client import probe
from .const import (
    CONF_DEVICES, CONF_RX_DIAGNOSTICS, CONF_SYNC_INTERVAL, CONF_SYNC_MODE, DEFAULT_PORT,
    DEFAULT_RX_DIAGNOSTICS, DEFAULT_SYNC_INTERVAL, DEFAULT_SYNC_MODE, DOMAIN,
    RX_DIAGNOSTIC_MODES, SYNC_MODES,
)
from .protocol import Address


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip().lower()
            port = user_input[CONF_PORT]
            if not host:
                errors["base"] = "invalid_host"
            else:
                await self.async_set_unique_id(f"{host}:{port}")
                self._abort_if_unique_id_configured()
                try:
                    await probe(host, port)
                except (OSError, TimeoutError, ValueError):
                    errors["base"] = "cannot_connect"
                else:
                    return self.async_create_entry(
                        title=f"Intertechno CUL ({host}:{port})",
                        data={CONF_HOST: host, CONF_PORT: port})
        return self.async_show_form(
            step_id="user", errors=errors,
            data_schema=vol.Schema({
                vol.Required(CONF_HOST, default=(user_input or {}).get(CONF_HOST, "")): str,
                vol.Required(CONF_PORT, default=(user_input or {}).get(CONF_PORT, DEFAULT_PORT)):
                    vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
            }))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return DeviceOptions()


class DeviceOptions(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        return self.async_show_menu(step_id="init", menu_options=["manual", "discover", "remove", "sync", "rx_diagnostics"])

    async def async_step_rx_diagnostics(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="", data={
                **self.config_entry.options,
                CONF_RX_DIAGNOSTICS: user_input[CONF_RX_DIAGNOSTICS],
            })
        return self.async_show_form(
            step_id="rx_diagnostics",
            data_schema=vol.Schema({
                vol.Required(CONF_RX_DIAGNOSTICS, default=self.config_entry.options.get(
                    CONF_RX_DIAGNOSTICS, DEFAULT_RX_DIAGNOSTICS)): SelectSelector(SelectSelectorConfig(
                        options=list(RX_DIAGNOSTIC_MODES), translation_key="rx_diagnostics",
                        mode=SelectSelectorMode.DROPDOWN)),
            }))

    async def async_step_sync(self, user_input=None):
        if user_input is not None:
            return self.async_create_entry(title="", data={
                **self.config_entry.options,
                CONF_SYNC_MODE: user_input[CONF_SYNC_MODE],
                CONF_SYNC_INTERVAL: user_input[CONF_SYNC_INTERVAL],
            })
        return self.async_show_form(
            step_id="sync",
            data_schema=vol.Schema({
                vol.Required(CONF_SYNC_MODE, default=self.config_entry.options.get(
                    CONF_SYNC_MODE, DEFAULT_SYNC_MODE)): SelectSelector(SelectSelectorConfig(
                        options=list(SYNC_MODES), translation_key="sync_mode",
                        mode=SelectSelectorMode.DROPDOWN)),
                vol.Required(CONF_SYNC_INTERVAL, default=self.config_entry.options.get(
                    CONF_SYNC_INTERVAL, DEFAULT_SYNC_INTERVAL)):
                    vol.All(vol.Coerce(int), vol.Range(min=60, max=86400)),
            }))

    def _devices(self):
        return dict(self.config_entry.options.get(CONF_DEVICES, {}))

    def _save(self, devices):
        return self.async_create_entry(title="", data={
            **self.config_entry.options, CONF_DEVICES: devices,
        })

    async def async_step_manual(self, user_input=None):
        errors = {}
        if user_input is not None:
            protocol = user_input["protocol"]
            code = user_input["address"].strip().upper()
            channel = user_input["channel"] if protocol == "v3" else 0
            name = user_input[CONF_NAME].strip()
            try:
                if protocol == "v3" and code.isdecimal() and len(code) != 26:
                    decimal = int(code)
                    if not 0 <= decimal < 2**26:
                        raise ValueError("Invalid address")
                    code = f"{decimal:026b}"
                address = Address(protocol, code, channel)
                if not name:
                    raise ValueError("Empty name")
            except ValueError:
                errors["base"] = "invalid_device"
            else:
                devices = self._devices()
                if address.key in devices:
                    errors["base"] = "already_added"
                else:
                    devices[address.key] = name
                    return self._save(devices)
        return self.async_show_form(
            step_id="manual", errors=errors,
            data_schema=vol.Schema({
                vol.Required(CONF_NAME, default=(user_input or {}).get(CONF_NAME, "")): str,
                vol.Required("protocol", default=(user_input or {}).get("protocol", "v3")):
                    vol.In({"v1": "Intertechno V1", "v3": "Intertechno V3"}),
                vol.Required("address", default=(user_input or {}).get("address", "")): str,
                vol.Required("channel", default=(user_input or {}).get("channel", 0)):
                    vol.All(vol.Coerce(int), vol.Range(min=0, max=15)),
            }))

    async def async_step_discover(self, user_input=None):
        hub = getattr(self.config_entry, "runtime_data", None)
        devices = self._devices()
        if user_input is not None:
            key = user_input["device"]
            name = user_input[CONF_NAME].strip()
            if key not in devices and name:
                try:
                    Address.from_key(key)
                except ValueError:
                    return self.async_abort(reason="invalid_device")
                devices[key] = name
                return self._save(devices)
        options = {}
        if hub is not None:
            for key, frame in reversed(hub.discovered.items()):
                if key not in devices:
                    addr = frame.address
                    label = (addr.code if addr.protocol == "v1"
                             else f"{int(addr.code, 2)} / CH {addr.channel}")
                    options[key] = f"{addr.protocol.upper()} {label} ({frame.rssi} dBm)"
        if not options:
            return self.async_abort(reason="no_devices")
        return self.async_show_form(
            step_id="discover",
            data_schema=vol.Schema({
                vol.Required("device"): vol.In(options),
                vol.Required(CONF_NAME): str,
            }))

    async def async_step_remove(self, user_input=None):
        devices = self._devices()
        if not devices:
            return self.async_abort(reason="no_configured_devices")
        if user_input is not None:
            devices.pop(user_input["device"], None)
            return self._save(devices)
        return self.async_show_form(step_id="remove", data_schema=vol.Schema({
            vol.Required("device"): vol.In(devices),
        }))
