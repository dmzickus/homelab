# network-pi (deprecated)

> **Deprecated.** This was retired in 2026 and is kept only as a reference.

A Raspberry Pi 3B running three containers on one Docker bridge:
- **Pi-hole** for network-wide ad blocking and local `*.home.lan` DNS records
- **Unbound** as a recursive resolver, so DNS queries never went to a third party like 8.8.8.8
- **Caddy** as a plain-HTTP reverse proxy, so every service got a friendly `*.home.lan` name instead of an IP and port

## Why it was retired
- **Routing moved to OPNsense.** The network now runs through an OPNsense VM with VLANs and a managed switch. OPNsense handles DHCP, DNS and recursive Unbound resolution itself, so a separate DNS Pi became an extra single point of failure. If the Pi went down, the whole network lost DNS.
- **Remote access changed.** Services are now reached over Tailscale and a Cloudflare Tunnel with real hostnames and TLS, which beats plain-HTTP `.home.lan` names that only worked on the home LAN.
- **The router it was built for is gone.** The setup assumed an Eero pointing its DNS at the Pi.

[`SETUP.md`](SETUP.md) is the original deploy guide. IPs are placeholders (`192.168.X.X`).
