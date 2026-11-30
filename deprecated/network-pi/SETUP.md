# Network Pi Setup Guide
## Stack: Pi-hole + Unbound + Caddy on Raspberry Pi 3B

---

## Prerequisites

- Raspberry Pi 3B running Raspberry Pi OS Lite (64-bit recommended)
- Docker + Docker Compose installed
- Static IP reservation set in the Eero app for this Pi

### Install Docker on the Pi
```bash
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER
# Log out and back in for group change to take effect
```

---

## Step 1 — Fill in your IPs

Edit these files and replace every `192.168.X.X` placeholder:

| File | What to set |
|---|---|
| `caddy/Caddyfile` | IP of each service host (Pi 5, home server, HA) |
| `pihole/etc-pihole/custom.list` | IP of THIS Pi (the network Pi) |

> All `*.home.lan` DNS entries point to THIS Pi's IP.
> Caddy then proxies traffic to the actual service.

---

## Step 2 — Set your Pi-hole password

Edit `.env`:
```
PIHOLE_PASSWORD=your_secure_password_here
```

---

## Step 3 — Deploy

```bash
cd network-pi
docker compose up -d
```

Check everything started:
```bash
docker compose ps
docker compose logs -f
```

---

## Step 4 — Point Eero to Pi-hole

1. Open the **Eero app**
2. Go to **Settings → Network Settings → DNS**
3. Set **Custom DNS** to the Pi's static IP
4. Save — all devices on your network now use Pi-hole

> Do NOT set a secondary DNS here (e.g. 8.8.8.8). A fallback bypasses
> Pi-hole entirely, defeating ad blocking.

---

## Step 5 — Add local DNS records in Pi-hole

The `custom.list` file is volume-mounted and pre-populated. After the
stack is up, verify records are loaded:

```bash
# Should return the Pi's IP for each .home.lan name
nslookup jellyfin.home.lan <PI_IP>
```

If you need to add more services later, either:
- Edit `pihole/etc-pihole/custom.list` and restart Pi-hole, or
- Use the Pi-hole web UI at `http://pihole.home.lan` → Local DNS → DNS Records

---

## Service URLs (after deploy)

| Service | URL |
|---|---|
| Pi-hole UI | http://pihole.home.lan |
| Jellyfin | http://jellyfin.home.lan |
| Gitea | http://gitea.home.lan |
| Home Assistant | http://homeassistant.home.lan |
| Radarr | http://radarr.home.lan |
| Sonarr | http://sonarr.home.lan |
| Prowlarr | http://prowlarr.home.lan |
| Bazarr | http://bazarr.home.lan |
| Readarr | http://readarr.home.lan |

---

## Adding a new service

1. Add a line to `caddy/Caddyfile`:
```
myservice.home.lan {
    reverse_proxy 192.168.X.X:PORT
}
```

2. Add a DNS record to `pihole/etc-pihole/custom.list`:
```
192.168.X.X myservice.home.lan   # ← this Pi's IP
```

3. Reload:
```bash
docker compose exec caddy caddy reload --config /etc/caddy/Caddyfile
docker compose restart pihole
```

---

## Troubleshooting

**DNS not resolving:**
```bash
# Check Pi-hole is listening on port 53
docker compose logs pihole
# Test from another machine
nslookup jellyfin.home.lan <PI_IP>
```

**Caddy not proxying:**
```bash
docker compose logs caddy
# Check the target service is reachable from the Pi
curl http://192.168.X.X:8096   # e.g. Jellyfin
```

**Pi-hole blocking something it shouldn't:**
- Go to `http://pihole.home.lan/admin` → Whitelist
