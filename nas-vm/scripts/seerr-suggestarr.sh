#!/usr/bin/env bash
# Seerr HEVC defaults + Tag Requests, and deploy SuggestArr (localhost-only).
set -euo pipefail
set -a; . ~/.arr.env; set +a
TS=$(date +%Y%m%d-%H%M%S)

echo "== Seerr: default profile -> HEVC 5.1 1080p, Tag Requests on"
sudo docker exec -e K="$SEERR_API_KEY" seerr node -e '
const h={"X-Api-Key":process.env.K,"Content-Type":"application/json"};
(async()=>{for(const [s,p] of [["radarr",9],["sonarr",8]]){
  const u="http://localhost:5055/api/v1/settings/"+s;
  const c=(await (await fetch(u,{headers:h})).json())[0];
  c.activeProfileId=p; c.activeProfileName="HEVC 5.1 1080p"; c.tagRequests=true;
  if(s==="sonarr"){c.activeAnimeProfileId=p; c.activeAnimeProfileName="HEVC 5.1 1080p";}
  const r=await fetch(u+"/"+c.id,{method:"PUT",headers:h,body:JSON.stringify(c)});
  console.log("  "+s+": HTTP "+r.status);
}})().catch(e=>{console.error(e);process.exit(1)})'

echo "== SuggestArr: compose service"
cd /opt/media-stack
if ! grep -q '^  suggestarr:' compose.yaml; then
  sudo cp compose.yaml compose.yaml.bak.$TS
  sudo python3 - <<'PY'
p="/opt/media-stack/compose.yaml"
s=open(p).read()
svc='''  suggestarr:
    image: ciuse99/suggestarr:latest
    container_name: suggestarr
    environment:
      - TZ=America/New_York
      - LOG_LEVEL=info
      - SUGGESTARR_PORT=5000
    volumes:
      - ${APPDATA}/suggestarr:/app/config/config_files
    ports:
      - 127.0.0.1:5000:5000   # UI via ssh -L 5000:localhost:5000 nas-vm
    healthcheck:
      test: ["CMD", "python3", "-c", "import urllib.request;urllib.request.urlopen('http://127.0.0.1:5000')"]
      interval: 60s
      timeout: 10s
      retries: 3
    mem_limit: 512m
    restart: unless-stopped
'''
i=s.index("\nnetworks:\n")
open(p,"w").write(s[:i+1]+svc+s[i+1:])
PY
fi
sudo mkdir -p /opt/media-stack/appdata/suggestarr
sudo chown spottyconnection: /opt/media-stack/appdata/suggestarr
sudo docker compose config -q && sudo docker compose up -d suggestarr 2>&1 | tail -2
sleep 20; sudo docker ps --filter name=suggestarr --format '{{.Names}}  {{.Status}}'
echo "done (compose backup: compose.yaml.bak.$TS)"
