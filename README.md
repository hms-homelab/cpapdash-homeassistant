# CpapDash for Home Assistant

A Home Assistant integration for [hms-cpap](https://github.com/hms-homelab/hms-cpap), the self-hosted CPAP data collector. It brings an hms-cpap server's nights, the night in progress and its machines into Home Assistant as entities, buttons and services, set up from the UI, with or without an MQTT broker.

Needs hms-cpap 7.8.0 or later. Recommended:

- **The [hms-cpap Home Assistant add-on](https://github.com/hms-homelab/hms-cpap-ha-addon)**, on Home Assistant OS or Supervised. It is found automatically.
- **The Docker image** `ghcr.io/hms-homelab/hms-cpap`, on any other Home Assistant. See [hms-cpap](https://github.com/hms-homelab/hms-cpap#raspberry-pi-and-linux-docker) for the `docker run` line.

## What it does

- **Same entities as MQTT discovery**, by the same unique ids. When a machine already has MQTT entities, setup asks whether its entities keep those entity ids, so their history continues, or get new ones.
- **Pushed, not polled**: hms-cpap sends a snapshot when the integration connects, then each change as it happens (`iot_class: local_push`).
- **Found automatically**: the CpapDash add-on announces itself to Home Assistant, and an hms-cpap on the network advertises `_cpapdash._tcp`. A typed address works too.

## How it works with MQTT

While this integration is installed, CpapDash sends its machines to Home Assistant only through it, not over MQTT, and the MQTT integration removes their MQTT entities by itself. If those machines had MQTT entities, setup names them and asks once whether this integration takes over their entity ids, so their history continues, or uses new ones. If Home Assistant is offline, CpapDash keeps recording every night and these entities update when Home Assistant is back. To use MQTT again, remove this integration, or press **Send over MQTT again** on the CpapDash Devices page.

## Installation

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=hms-homelab&repository=cpapdash-homeassistant&category=integration)

1. Press the button above to open this repository in your Home Assistant's Marketplace.
2. Download **CpapDash** and restart Home Assistant.
3. A CpapDash server on your network shows up under **Settings > Devices & services** as discovered. Otherwise choose **Add integration > CpapDash** and type its address, for example `http://192.168.1.20:8893`.

## Related

- [hms-cpap](https://github.com/hms-homelab/hms-cpap): the server.
- [hms-cpap-ha-addon](https://github.com/hms-homelab/hms-cpap-ha-addon): hms-cpap as a Home Assistant add-on.

## License

MIT. Not a medical device; for information only.
