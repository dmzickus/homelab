#!/usr/bin/env python3
"""Daily media budget check (movies+TV vs 2.0 TB).
Over 2.00 TB -> turn ON Maintainerr 'Over Budget' groups (5, 6) and pause Radarr popular list auto-add.
Under 1.95 TB -> turn them OFF and resume auto-add. In between: no change (hysteresis)."""
import json, os, shlex, urllib.request, datetime
HIGH, LOW = 2.00e12, 1.95e12   # raised from 1.5 TB by Dylan 2026-11-25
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
