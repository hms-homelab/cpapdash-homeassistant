# CpapDash for Home Assistant

A Home Assistant integration for [hms-cpap](https://github.com/hms-homelab/hms-cpap), the self-hosted CPAP data collector. It brings an hms-cpap server's nights, the night in progress and its machines into Home Assistant as entities, buttons and services, set up from the UI, with or without an MQTT broker.

> Under development. It needs an hms-cpap release that serves `/api/ha/watch`; that release is not out yet.

## What it does

- **Same entities as MQTT discovery**, by the same unique ids, so a machine moved from MQTT to the integration keeps its history in Home Assistant.
- **Pushed, not polled**: hms-cpap sends a snapshot when the integration connects, then each change as it happens (`iot_class: local_push`).
- **Found automatically**: the CpapDash add-on announces itself to Home Assistant, and an hms-cpap on the network advertises `_cpapdash._tcp`. A typed address works too.

## How it works with MQTT

While this integration is installed, CpapDash sends its machines to Home Assistant only through it, and their MQTT entities move here with their history. If Home Assistant is offline, CpapDash keeps recording every night and these entities update when Home Assistant is back. To use MQTT again, remove this integration, or press **Send over MQTT again** on the CpapDash Devices page.

## Installation

Not yet available. Once released it installs from the Home Assistant Marketplace.

## Related

- [hms-cpap](https://github.com/hms-homelab/hms-cpap): the server.
- [hms-cpap-ha-addon](https://github.com/hms-homelab/hms-cpap-ha-addon): hms-cpap as a Home Assistant add-on.

## License

MIT. Not a medical device; for information only.
