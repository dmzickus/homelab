# homelab

Configs and scripts for the self-hosted setup I run between my apartment and home: media, photos, music, home automation, and the networking that ties it together.

The live machines are the source of truth. This repo is refreshed from them with `tools/collect-nas-vm.py`, and secrets live only in each host's `.env` (see the `.env.example` files).

## Hosts
| Host | Hardware | Role |
|---|---|---|
| **nas-vm** | Debian 13 VM on a Proxmox host | OpenMediaVault + mergerfs pool. Docker stack for Jellyfin, Immich, Navidrome, Jellystat, Seerr and more |
| **Home Assistant** | Raspberry Pi 5, HAOS | ZHA Zigbee, a Mosquitto MQTT broker for my [custom ESP devices](https://github.com/dmzickus/embedded-projects), Alexa voice control |
| **OPNsense** | VM | Router/firewall with VLANs for trusted devices, IoT, media and guests, behind a managed switch |
| **HP Z240** | Workstation | Docker host and Intel QSV transcode node |
| **exit-pi** | Raspberry Pi | Tailscale exit node |

Tailscale connects everything across the two locations. Public-facing services go through a Cloudflare Tunnel, so no ports are opened on the router.

## Layout
- [`nas-vm/media-stack/`](nas-vm/media-stack): Docker Compose for the media and photo stack:
  - **Jellyfin**, with QSV hardware transcoding and a custom pre-roll/"preshow" generator (`bin/preshow.py`)
  - **Immich**, with machine learning, Postgres with VectorChord, and Valkey
  - **Navidrome** and **beets** for music
  - **Jellystat**, **Seerr**, **Maintainerr**, **Trailarr** and **SuggestArr**
  - **cloudflared**

  Configs and databases live on NVMe, regenerable caches and thumbnails on a separate HDD, and media on the pool.
- [`nas-vm/scripts/`](nas-vm/scripts): maintenance jobs: photo backups, a library audit, and a storage budget that rotates unwatched media out automatically
- [`couchbox/phone-pads/`](couchbox/phone-pads): phone-as-gamepad servers for the couch game box, with headless Android player slots that scale up as people join
- [`living-room-audio/`](living-room-audio): settings and wiring notes for the thrift-store surround system on the apartment TV ([write-up](https://dylanzickus.com/thrift-surround/))
- [`deprecated/network-pi/`](deprecated/network-pi): the old Pi-hole + Unbound + Caddy DNS box, kept for reference (see its README for why it was retired)
- [`tools/`](tools): the script that exports configs from the live hosts with secrets stripped

## Related
- [home-assistant-config](https://github.com/dmzickus/home-assistant-config): the live Home Assistant config (automations, scripts, dashboards), exported nightly from HA itself
- [homelab-ops](https://github.com/dmzickus/homelab-ops): a Claude-driven daily monitoring and maintenance agent for these machines
- [embedded-projects](https://github.com/dmzickus/embedded-projects): firmware for the ESP32/ESP8266 devices Home Assistant talks to
- Write-ups: [dylanzickus.com](https://dylanzickus.com)
