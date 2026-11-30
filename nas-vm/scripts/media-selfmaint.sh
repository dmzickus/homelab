#!/usr/bin/env bash
# Installs the daily 1.5 TB budget check + documents today's setup in POLICY.md.
set -euo pipefail
mkdir -p ~/bin ~/logs

cat > ~/bin/media-budget.py <<'PY'
#!/usr/bin/env python3
"""Daily media budget check (movies+TV vs 1.5 TB).
Over 1.50 TB -> turn ON Maintainerr 'Over Budget' groups (5, 6) and pause Radarr popular list auto-add.
Under 1.45 TB -> turn them OFF and resume auto-add. In between: no change (hysteresis)."""
import json, os, shlex, urllib.request, datetime
HIGH, LOW = 1.50e12, 1.45e12
BUDGET_GROUPS = (5, 6)
POPULAR_LIST_ID = 1
env = {}
for line in open(os.path.expanduser("~/.arr.env")):
    if "=" in line and not line.lstrip().startswith("#"):
        k, v = line.split("=", 1); env[k.strip()] = (shlex.split(v.strip(), comments=True) or [""])[0]

def call(url, method="GET", body=None, key=None):
    h = {"Content-Type": "application/json"}
    if key: h["X-Api-Key"] = key
    req = urllib.request.Request(url, method=method, headers=h,
                                 data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(req, timeout=60) as r:
        t = r.read().decode(); return json.loads(t) if t.strip() else None

R, S, M = "http://127.0.0.1:7878/api/v3", "http://127.0.0.1:8989/api/v3", "http://127.0.0.1:6246/api"
rk, sk = env["RADARR_API_KEY"], env["SONARR_API_KEY"]
movies = sum(m.get("sizeOnDisk", 0) for m in call(R + "/movie", key=rk))
tv = sum(s.get("statistics", {}).get("sizeOnDisk", 0) for s in call(S + "/series", key=sk))
total = movies + tv
want = True if total > HIGH else False if total < LOW else None

changes = []
if want is not None:
    for gid in BUDGET_GROUPS:
        g = call(f"{M}/rules/{gid}")
        if g["isActive"] == want: continue
        c = g["collection"]
        body = {k: g.get(k) for k in ("id", "name", "description", "libraryId", "dataType", "useRules")}
        body.update(isActive=want, arrAction=c["arrAction"], radarrSettingsId=c.get("radarrSettingsId"),
                    sonarrSettingsId=c.get("sonarrSettingsId"),
                    collection={k: c[k] for k in ("deleteAfterDays", "visibleOnHome", "visibleOnRecommended",
                                                  "listExclusions", "forceSeerr", "arrAction", "keepLogsForMonths")},
                    rules=[json.loads(r["ruleJson"]) for r in g["rules"]])
        body.update({k: body["collection"][k] for k in body["collection"]})
        call(f"{M}/rules", "PUT", body); changes.append(f"group {gid} active={want}")
    il = call(f"{R}/importlist/{POPULAR_LIST_ID}", key=rk)
    if il["enableAuto"] == want:          # over budget -> auto-add must be OFF
        il["enableAuto"] = not want
        call(f"{R}/importlist/{POPULAR_LIST_ID}", "PUT", il, key=rk); changes.append(f"popular list auto-add={not want}")

state = {"time": datetime.datetime.now().isoformat(timespec="seconds"), "movies_tb": round(movies/1e12, 3),
         "tv_tb": round(tv/1e12, 3), "total_tb": round(total/1e12, 3),
         "mode": "over-budget" if want else "under-budget" if want is False else "hold", "changes": changes}
json.dump(state, open(os.path.expanduser("~/logs/media-budget.json"), "w"), indent=1)
print(json.dumps(state))
PY
chmod 755 ~/bin/media-budget.py

# daily at 05:40, log to ~/logs
( crontab -l 2>/dev/null | grep -v media-budget.py; echo '40 5 * * * $HOME/bin/media-budget.py >> $HOME/logs/media-budget.log 2>&1' ) | crontab -

# document in POLICY.md
P=/opt/ops/POLICY.md
sudo cp "$P" "$P.bak.$(date +%Y%m%d-%H%M%S)"
sudo sed -i 's|LAN :6246|localhost-only :6246 (managed via ops connector)|' "$P"
grep -q '## Media self-maintenance' "$P" || sudo tee -a "$P" >/dev/null <<'MD'

## Media self-maintenance (approved by Dylan 2026-11-18)
- Intake: Radarr "TMDb Popular (auto-popular)" list (tag auto-popular, HEVC profile 9); SuggestArr weekly job
  (Gemini, max 3/user, 15/run, requests as Seerr user `suggestarr` -> arr tag `8-suggestarr`); Seerr requests
  default to HEVC 5.1 1080p (Radarr 9 / Sonarr 8) with Tag Requests on.
- Rotation (Maintainerr, 14-day Leaving Soon grace): group 4 auto-popular unplayed 45d; 7 suggested movies
  unplayed 60d; 8 suggested shows unstarted 60d; plus groups 1-3 from 2026-11-17. `keep` tag always protects.
- Budget: ~/bin/media-budget.py (cron 05:40, log ~/logs/media-budget.log, state ~/logs/media-budget.json).
  movies+TV > 1.50 TB -> activate groups 5 (movies unplayed 90d) + 6 (TV idle 60d) and pause popular-list
  auto-add; < 1.45 TB -> reverse. Letting this run = approved; changing thresholds/rules = NEEDS DYLAN.
- Subtitles: Bazarr English profile is default for all new items; providers opensubtitlescom, podnapisi,
  yifysubtitles, gestdown.
- Maintainerr API gotcha: rule-group settings (deleteAfterDays, visibility) only stick when sent inside a
  nested `collection` object on PUT /api/rules.
- SuggestArr: LAN :5000 (has its own login); settings UI may not persist library picks — JELLYFIN_LIBRARIES
  (with ids) was set directly in appdata/suggestarr/config.yaml.
MD

echo "== first run:"; ~/bin/media-budget.py
