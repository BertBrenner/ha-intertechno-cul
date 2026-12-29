# Intertechno via CUL

Independent Home Assistant custom integration for Intertechno V1 (tri-state) and V3 (self-learning) 433 MHz switches, using a culfw/a-culfw gateway via raw TCP. No FHEM, MQTT or Homegear required.

**Status: 0.1.4 experimental.** Protocol and simulated TCP tests are included; not yet validated on real Home Assistant hardware.

## Install

In HACS add this repository as a custom repository of type Integration, install Intertechno via CUL and restart Home Assistant. Alternatively copy `custom_components/intertechno_cul` into `/config/custom_components/` and restart HA.

Before setup, disconnect all other clients (including ha-maplecun and FHEM) from the CUL. Configure ser2net in raw TCP mode. Add Intertechno via CUL via Settings > Devices & services, supply the gateway host and TCP port. The integration checks the firmware response and sets receive mode X21.

## Add a switch

* Press the existing remote, then open the integration's options and choose Adopt detected device. Only adopt your own devices.
* Or choose Add manually. V1 accepts the ten-character tri-state code (standard FF/F0 commands). V3 accepts a decimal sender ID or 26 binary digits and a **zero-based** channel (0–15).
* To pair a self-learning outlet to a new address, create the switch first, put the outlet into pairing mode according to its manual and turn the newly configured switch on. No automatic pairing/reset sequences are sent.

Switch state is assumed, not confirmed by the outlet. Received remote telegrams update it; sending waits for the CUL firmware command echo, not proof of RF transmission or receipt. The gateway diagnostic sensor Last transmission exposes the command and response; a timeout or mismatch raises an error and does not change the assumed switch state. The last known assumed state is restored after Home Assistant restarts or integration reloads using the Home Assistant restore-state mechanism, including when the CUL was unavailable before shutdown. A newly configured switch without a saved state remains unknown until a relevant command is sent or received. A fresh remote telegram during setup takes precedence over the stored state. Restoration itself sends no RF commands.

The integration does not replay commands on reconnect. By default it transmits only explicit switch actions. The optional synchronization described below periodically retransmits known assumed states; the firmware retains control over its own transmission limits. Keep raw TCP ports within a trusted LAN; do not expose them to the Internet. This integration is not suitable for safety-critical loads.

## Periodic synchronization

Open the integration options and choose **Periodic synchronization**. It is disabled by default. Select on and off, off only, or on only; the default interval is 300 seconds (60–86400 seconds configurable). These settings apply to all switches on this gateway, both V1 and V3.

Commands are spread over the interval (at least one second between background commands). Disconnected gateways and switches with unknown states are skipped; failed transmissions are not immediately retried. Received remote commands update the assumed state used for the next synchronization. A synchronization never confirms the physical outlet state or changes the assumed state. Manual operation directly at an outlet may be overridden. Restored known states participate in the first scheduled synchronization; there is no immediate transmission on startup. If Home Assistant loses power abruptly, restoration may use the last saved snapshot rather than the very last command. After upgrading from a version that did not restore states, a switch may need to be operated once to establish a known state.

## Receive diagnostics

Open integration options and choose **Receive diagnostics**. Disabled by default. Metadata mode logs the apparent telegram type, line length and cumulative count, not the payload. Unknown console lines may also appear as type "other"; these are not proof of radio reception. Known switch frames and command echoes are handled as before. Raw mode is for controlled tests with your own or authorized transmitters only. No raw payloads are added to entities or retained by this integration; if raw mode is selected, recognized wire forms appear in the regular Home Assistant log. Do not enable raw mode for unrelated transmitters.

Set the diagnostic logger to INFO in `configuration.yaml` (merge into any existing logger configuration):

```yaml
logger:
  logs:
    custom_components.intertechno_cul.rx_diagnostics: info
```

Or set the logger level at runtime with the Home Assistant action `logger.set_level`. Log lines contain "CUL RX unhandled". At most 60 received-line records are written per minute, with a suppression summary on subsequent reception. Counts are cumulative per integration session and reset on reload; ordinary HA log rotation applies. No additional CUL commands, radio mode changes, or device adoption are performed. Only data actually delivered by the firmware can be observed.

## Scope

Supports one radio per TCP endpoint, multiple independent gateway entries, standard V1/V3 switch messages with RSSI, discovery, manual add/remove, and gateway diagnostics. USB, stackable prefixes, dimmers, custom V1 command suffixes and other RF protocols are not implemented. Discovered devices are kept in memory and require explicit approval; after adoption the entry reloads, so press the other remotes again if needed.

## Development

Python 3.12+; no runtime library dependencies beyond Home Assistant.

```sh
python -m unittest discover -s tests -v
```

Wire protocol references: [Intertechno code calculation](https://wiki.fhem.de/wiki/Intertechno_Code_Berechnung) and [culfw command reference](https://github.com/heliflieger/a-culfw/blob/master/culfw/docs/commandref.html). Independently implemented; no source code from ha-maplecun was reused.

MIT license.
