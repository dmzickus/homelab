import json, os, re, shlex, sys, urllib.parse, urllib.request
from collections import defaultdict
MOVIES_DIR = os.environ.get("MOVIES_DIR", "/srv/mergerfs/pool/data/media/movies")
RADARR_URL = os.environ.get("RADARR_URL", "http://localhost:7878").rstrip("/")
RADARR_KEY = os.environ.get("RADARR_API_KEY")
JF_URL = os.environ.get("JELLYFIN_URL", "http://localhost:8096").rstrip("/")
JF_KEY = os.environ.get("JELLYFIN_API_KEY")
VIDEO_EXT = {".mkv",".mp4",".avi",".m4v",".mov",".ts",".wmv"}
YEAR = re.compile(r".+ \(\d{4}\)$")
SKIP = ("sample","-trailer","-featurette","-behindthescenes")
def gj(u,h):
    with urllib.request.urlopen(urllib.request.Request(u,headers=h),timeout=30) as r: return json.load(r)
def vids(d):
    return sorted(n for n in os.listdir(d) if os.path.isfile(os.path.join(d,n)) and os.path.splitext(n)[1].lower() in VIDEO_EXT and not any(s in n.lower() for s in SKIP))
folders = sorted(d for d in os.listdir(MOVIES_DIR) if os.path.isdir(os.path.join(MOVIES_DIR,d)))
radarr = None
try: radarr = {os.path.basename(m["path"].rstrip("/")):(m.get("movieFile") or {}).get("relativePath") for m in gj(RADARR_URL+"/api/v3/movie",{"X-Api-Key":RADARR_KEY})}
except Exception as e: print(f"[!] Radarr unreachable ({e})")
print("\n=== 1. Pack / leftover folders ===")
bad = [f for f in folders if not YEAR.match(f)]
for f in bad: print(f"  {f}  [{len(vids(os.path.join(MOVIES_DIR,f)))} videos]")
if not bad: print("  none")
print("\n=== 2. Folders with >1 video ===")
hit=False
for f in folders:
    v=vids(os.path.join(MOVIES_DIR,f))
    if len(v)<2 or f in bad: continue
    hit=True; t=radarr.get(f) if radarr else None; print(f"  {f}")
    for x in v: print(f"     {os.path.getsize(os.path.join(MOVIES_DIR,f,x))/1e9:6.1f} GB  {x}{'  <- Radarr tracks' if x==t else ''}")
    if t:
        for x in v:
            if x!=t: print("     rm "+shlex.quote(os.path.join(MOVIES_DIR,f,x)))
if not hit: print("  none")
if radarr is not None:
    print("\n=== 3. Folders Radarr doesn't track ===")
    u=[f for f in folders if f not in radarr and f not in bad]
    for f in u: print("  "+f)
    if not u: print("  none")
print("\n=== 4. Jellyfin movies sharing a TMDB id ===")
try:
    q=urllib.parse.urlencode({"IncludeItemTypes":"Movie","Recursive":"true","Fields":"ProviderIds,Path,ProductionYear"})
    by=defaultdict(list)
    for it in gj(f"{JF_URL}/Items?{q}",{"Authorization":f'MediaBrowser Token="{JF_KEY}"'})["Items"]:
        t=(it.get("ProviderIds") or {}).get("Tmdb")
        if t: by[t].append(it)
    hit=False
    for t,its in sorted(by.items()):
        if len({os.path.dirname(i.get("Path","")) for i in its})<2: continue
        hit=True; print(f"  TMDB {t}:")
        for i in its: print(f"     {i.get('Name')} ({i.get('ProductionYear')})  <- {os.path.basename(os.path.dirname(i.get('Path','')))}")
    if not hit: print("  none")
except Exception as e: print(f"[!] Jellyfin unreachable ({e})")
print("\nReport only - nothing changed.")
