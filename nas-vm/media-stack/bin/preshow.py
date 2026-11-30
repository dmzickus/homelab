#!/usr/bin/env python3
"""
preshow.py — nightly "preshow" builder for Jellyfin cinema mode.

Builds N merged preroll videos, each:
  logo card -> rating card -> upcoming trailer -> rating card -> owned trailer
  -> feature preroll (or seasonal clip) -> "feature presentation" card
with fades through black, loudness-normalized 5.1 AC3 audio and 1080p24 H.264
video so every client (Roku included) direct-plays a single file.

Matching (v3): preshows are built per rating tier (G / PG / PG-13 / R) and genre
family, with trailers rated the same as the tier wherever the pool allows. Each
preshow's .nfo is tagged with the titles of the movies it fits, and Cinema Mode's
"Name" rule (title == tag) plays one of those before that movie; its rating limit
stays on as a safety net, and its Genre rule catches movies added since the build.

Per account: every build is logged (.work/lineups.json). Each night the script
reads who played which preshow (or, failing that, which movie) and blocks, per
Jellyfin user, tonight's preshows holding a trailer that user saw in the last
SEEN_DAYS days (user policy BlockedTags "preshow-NN"; every movie keeps at least
one preshow per user). Other accounts can still get them.

Runs on the host; ffmpeg runs inside the Jellyfin container (docker exec).
Normalized clips and cards are cached in <preshow>/.work, so only new trailers
get encoded on later nights.

Usage:
  preshow.py              build COUNT preshows
  preshow.py --dry-run    print tonight's lineups, encode nothing
  preshow.py --count 1    quick test build
  preshow.py --season halloween   force a season theme (testing)
"""
import argparse, datetime as dt, fcntl, hashlib, json, os, random, re, shutil, subprocess, sys, time

# ---------------------------------------------------------------- config
COUNT        = int(os.environ.get("PRESHOW_COUNT", 18))
CONTAINER    = os.environ.get("PRESHOW_CONTAINER", "jellyfin")   # "" = run ffmpeg locally
FF           = os.environ.get("PRESHOW_FFMPEG", "/usr/lib/jellyfin-ffmpeg/ffmpeg")
FFPROBE      = os.environ.get("PRESHOW_FFPROBE", "/usr/lib/jellyfin-ffmpeg/ffprobe")
HOST_MEDIA   = os.environ.get("PRESHOW_HOST_MEDIA", "/srv/mergerfs/pool/data/media")
CT_MEDIA     = os.environ.get("PRESHOW_CT_MEDIA", "/data/media")
OLD_PREFIXES = ["/mnt/storage_pool/media"]       # legacy Jellyfin library paths -> CT_MEDIA
UPCOMING_DIR = "trailers"
FEATURE_DIR  = "prerolls/feature"
SEASONAL_DIR = "prerolls/seasonal"
ADS_DIR      = "prerolls/ads"                    # year-round sponsor spots; ads/<season>/ for seasonal ones
AD_CHANCE    = float(os.environ.get("PRESHOW_AD_CHANCE", 0.35))                              # share of preshows that get an ad block
AD_BLOCK     = (2, 3)                            # spots per ad block (min, max)
COMING_DIR   = "prerolls/coming-soon"            # "coming attractions" bumpers played before the trailers
COMING_CHANCE = float(os.environ.get("PRESHOW_COMING_CHANCE", 0.5))
OUT_DIR      = "prerolls/preshow"
ENV_FILE     = os.path.expanduser("~/.arr.env")
JF_URL       = "http://localhost:8096"           # as seen from inside the container
THEATER      = ("SPOTTY CONNECTION", "CINEMAS")
MAX_CLIP_S   = 240      # cap any single clip
FADE_S       = 0.5
MAX_TIER     = 3            # G 0, PG 1, PG-13 2, R 3 (NC-17 movies use R preshows)
SEEN_DAYS    = int(os.environ.get("PRESHOW_SEEN_DAYS", 30))   # per-user "already saw that trailer" window
PER_USER     = os.environ.get("PRESHOW_PER_USER", "1") != "0"   # 0 = don't touch user BlockedTags
UNRATED_LVL  = 2            # treat unrated trailers as PG-13
SEASONAL_LVL = 1            # seasonal clips count as PG (spooky stuff)
VERSION      = "2"          # bump to invalidate the clip cache after changing encode settings

VIDEO_EXT = (".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi", ".ts")
RATINGS   = ["G", "PG", "PG-13", "R", "NC-17"]
RATING_LVL = {"G": 0, "TV-Y": 0, "TV-Y7": 0, "TV-G": 0, "PG": 1, "TV-PG": 1,
              "PG-13": 2, "TV-14": 2, "R": 3, "TV-MA": 3, "NC-17": 4, "X": 4,
              "APPROVED": 1, "PASSED": 1, "GP": 1, "12": 2, "12A": 2, "15": 3, "18": 3}
FAMILIES = {   # genre family -> genres; each preshow is themed on one family
    "action": {"Action", "Adventure", "War", "Western", "Action & Adventure", "War & Politics"},
    "comedy": {"Comedy"},
    "family": {"Animation", "Family", "Kids"},
    "scifi":  {"Science Fiction", "Fantasy", "Sci-Fi & Fantasy"},
    "dark":   {"Horror", "Thriller", "Mystery", "Crime"},
    "drama":  {"Drama", "Romance", "History", "Music", "Documentary"},
}

SEASONS = {   # name: (subtitle, accent color, chord Hz); dates are in season_windows()
    "halloween":    ("HALLOWEEN SCREENINGS", "0xff7a1a", (220.0, 261.63, 329.63, 207.65)),
    "thanksgiving": ("HARVEST SCREENINGS",   "0xd9a441", (196.0, 246.94, 293.66, 392.0)),
    "christmas":    ("HOLIDAY SCREENINGS",   "0xd64545", (261.63, 329.63, 392.0, 523.25)),
}

def season_windows(year):
    """Halloween: October. Thanksgiving: Nov 1 to Thanksgiving Day (4th Thursday).
    Christmas: day after Thanksgiving through Jan 6 (Epiphany)."""
    nov1 = dt.date(year, 11, 1)
    tg = nov1 + dt.timedelta(days=(3 - nov1.weekday()) % 7 + 21)
    return {"halloween":    [(dt.date(year, 10, 1), dt.date(year, 10, 31))],
            "thanksgiving": [(nov1, tg)],
            "christmas":    [(tg + dt.timedelta(days=1), dt.date(year, 12, 31)), (dt.date(year, 1, 1), dt.date(year, 1, 6))]}
GOLD = "0xe8c26b"
ENC = ["-r", "24", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
       "-profile:v", "high", "-level", "4.1", "-g", "48", "-keyint_min", "48", "-sc_threshold", "0",
       "-c:a", "ac3", "-b:a", "448k", "-ar", "48000", "-f", "mpegts"]

# ---------------------------------------------------------------- helpers
def log(*a): print(time.strftime("%H:%M:%S"), *a, flush=True)
def ct2host(p): return HOST_MEDIA + p[len(CT_MEDIA):] if p.startswith(CT_MEDIA) else p
def host2ct(p): return CT_MEDIA + p[len(HOST_MEDIA):] if p.startswith(HOST_MEDIA) else p
def norm_api_path(p):
    for pre in OLD_PREFIXES:
        if p.startswith(pre): return CT_MEDIA + p[len(pre):]
    return p
def is_video(n): return n.lower().endswith(VIDEO_EXT) and not n.startswith(".")
def lvl(r):
    if not r: return None
    r = r.strip().upper()
    if r not in RATING_LVL: r = re.sub(r"^[A-Z]{2}-", "", r)   # "US-R" -> "R", but keep "PG-13"
    return RATING_LVL.get(r)

def ctx(cmd):
    """Run a command inside the container (or locally)."""
    full = (["docker", "exec", "-i", CONTAINER] if CONTAINER else []) + cmd
    return subprocess.run(full, capture_output=True, text=True, timeout=1800)

def ffmpeg(args, what):
    r = ctx([FF, "-nostdin", "-hide_banner", "-v", "error", "-y"] + args)
    if r.returncode != 0:
        log(f"  ! ffmpeg failed ({what}): {r.stderr.strip()[-400:]}")
        return False
    return True

def probe(ct_path):
    r = ctx([FFPROBE, "-v", "error", "-show_entries", "format=duration,start_time:stream=codec_type", "-of", "json", ct_path])
    try:
        j = json.loads(r.stdout)
        return (float(j["format"]["duration"]), any(s.get("codec_type") == "audio" for s in j.get("streams", [])),
                float(j["format"].get("start_time") or 0))
    except Exception:
        return None, False, 0.0

def jf_api(path, method="GET", body=None):
    key = load_key()
    if not key: return None
    curl = ["curl", "-s", "-m", "60", "-X", method, "-H", f"X-Emby-Token: {key}"]
    if body is not None: curl += ["-H", "Content-Type: application/json", "-d", json.dumps(body)]
    r = ctx(curl + [JF_URL + path])
    try: return json.loads(r.stdout) if r.stdout.strip() else {}
    except Exception: return None

_key = None
def load_key():
    global _key
    if _key is None:
        _key = os.environ.get("JELLYFIN_API_KEY", "")
        if not _key and os.path.exists(ENV_FILE):
            for line in open(ENV_FILE):
                m = re.match(r"\s*(?:export\s+)?JELLYFIN_API_KEY=(.*)", line)
                if m: _key = m.group(1).strip().strip("\"'")
    return _key

def jf_send(path, method, body):
    """POST/PUT JSON to Jellyfin; returns the HTTP status code as a string."""
    key = load_key()
    if not key: return "nokey"
    r = ctx(["curl", "-s", "-o", "/dev/null", "-w", "%{http_code}", "-m", "60", "-X", method,
             "-H", "X-Emby-Token: " + key, "-H", "Content-Type: application/json", "-d", json.dumps(body), JF_URL + path])
    return r.stdout.strip() or "000"

def load_json(p, default):
    try: return json.load(open(p))
    except Exception: return default

def parse_ts(s):
    try: return dt.datetime.fromisoformat((s or "")[:19]).replace(tzinfo=dt.timezone.utc)
    except ValueError: return None

def now_utc(): return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)

# ---------------------------------------------------------------- inventory
def inventory():
    up_root = f"{CT_MEDIA}/{UPCOMING_DIR}/"
    out_root = f"{CT_MEDIA}/{OUT_DIR}/"
    mock = os.environ.get("PRESHOW_MOCK_API")
    if mock:
        items = json.load(open(mock))
    else:
        j = jf_api("/Items?Recursive=true&IncludeItemTypes=Movie&Fields=Path,OfficialRating,Genres&EnableImages=false")
        items = (j or {}).get("Items", [])
        if not items: log("! Jellyfin API returned no movies; ratings will be unknown")
    upcoming, movies = [], []
    for it in items:
        p = norm_api_path(it.get("Path") or "")
        if not p or p.startswith(out_root) or p.startswith(f"{CT_MEDIA}/prerolls/"): continue
        rec = {"path": p, "name": it.get("Name") or os.path.basename(p),
               "rating": it.get("OfficialRating"), "genres": it.get("Genres") or []}
        (upcoming if p.startswith(up_root) else movies).append(rec)
    if not upcoming:   # API missing the trailers library: fall back to the folder
        d = ct2host(up_root)
        if os.path.isdir(d):
            upcoming = [{"path": host2ct(os.path.join(d, n)), "name": re.sub(r"\s*\(\d{4}\)$", "", os.path.splitext(n)[0]),
                         "rating": None, "genres": []} for n in sorted(os.listdir(d)) if is_video(n)]

    # owned trailers: look next to each movie file
    trailer_re = re.compile(r"-trailer\d*$", re.I)
    by_folder = {}
    for m in movies: by_folder.setdefault(os.path.dirname(ct2host(m["path"])), []).append(m)
    owned = []
    for folder, ms in by_folder.items():
        try: names = os.listdir(folder)
        except OSError: continue
        cands = [os.path.join(folder, n) for n in names if is_video(n) and trailer_re.search(os.path.splitext(n)[0])]
        for sub in ("trailers", "Trailers"):
            sd = os.path.join(folder, sub)
            if os.path.isdir(sd): cands += [os.path.join(sd, n) for n in os.listdir(sd) if is_video(n)]
        for c in cands:
            m = ms[0]
            if len(ms) > 1:  # loose files in a shared folder: match by name
                stem = os.path.basename(c).lower()
                m = next((x for x in ms if stem.startswith(os.path.splitext(os.path.basename(x["path"]))[0].lower())), None)
                if not m: continue
            owned.append({"path": host2ct(c), "name": m["name"], "rating": m["rating"], "genres": m["genres"]})

    def folder_clips(rel):
        d = f"{HOST_MEDIA}/{rel}"
        return [host2ct(os.path.join(d, n)) for n in sorted(os.listdir(d)) if is_video(n)] if os.path.isdir(d) else []
    return upcoming, owned, folder_clips(FEATURE_DIR), folder_clips, movies

def current_season(force=None, today=None):
    if force: return force if force in SEASONS else None
    t = today or dt.date.today()
    for name, windows in season_windows(t.year).items():
        if any(a <= t <= b for a, b in windows): return name
    return None

# ---------------------------------------------------------------- selection
def families(item): return {f for f, gs in FAMILIES.items() if gs & set(item.get("genres") or [])}
def eff_lvl(item, default=UNRATED_LVL):
    L = lvl(item.get("rating")); return default if L is None else L
def tier_of(item): return min(eff_lvl(item), MAX_TIER)

def pick(pool, used, history, seen=None, reuse=True, want=None):
    """Least-recently-used clip among those the fewest accounts saw recently.
    reuse=False: never repeat a clip within tonight's set (None when the pool runs dry)."""
    ok = [c for c in pool if want is None or want(c)]
    fresh = [c for c in ok if c["path"] not in used] or (ok if reuse else [])
    if not fresh: return None
    seen = seen or {}
    best = min(seen.get(c["path"], 0) for c in fresh)
    fresh = [c for c in fresh if seen.get(c["path"], 0) == best]
    fresh.sort(key=lambda c: history.get(c["path"], ""))       # least recently used first
    choice = random.choice(fresh[:max(3, len(fresh) // 2)])
    used.add(choice["path"])
    return choice

def capped(cap): return lambda c: eff_lvl(c, 0) <= cap

def pick_trailer(pool, tier, fam, used, history, seen, reuse=True, exclude=()):
    """Same rating as the tier and same genre family first; then same rating, any genre;
    then one rating lower (R/PG-13 only). Never higher."""
    steps = [(tier, True), (tier, False)] + ([(tier - 1, True), (tier - 1, False)] if tier >= 2 else [])
    for t, need_fam in steps:
        def want(c, t=t, need_fam=need_fam):
            return (eff_lvl(c) == t and c["name"] not in exclude
                    and (not need_fam or fam is None or fam in families(c)))
        c = pick(pool, used, history, seen, reuse, want)
        if c: return c
    return None

def allocate(count, weights):
    """Split count over weights (largest deficit first); every key gets one before any gets two."""
    keys = [k for k, w in sorted(weights.items(), key=lambda kv: (-kv[1], str(kv[0]))) if w > 0]
    if not keys or count <= 0: return {}
    out = {k: 0 for k in keys}
    for k in keys[:count]: out[k] = 1
    total = sum(weights[k] for k in keys)
    for _ in range(count - sum(out.values())):
        k = max(keys, key=lambda k: weights[k] / total * count - out[k])
        out[k] += 1
    return {k: v for k, v in out.items() if v}

def slots_for(count, movies):
    """[(tier, family)] sized to the library: more preshows where there are more movies."""
    by_tier = {}
    for m in movies: by_tier.setdefault(tier_of(m), []).append(m)
    slots = []
    for tier, k in sorted(allocate(count, {t: len(ms) for t, ms in by_tier.items()}).items()):
        fw = {}
        for m in by_tier[tier]:
            for f in families(m): fw[f] = fw.get(f, 0) + 1
        fams = allocate(k, fw) or {None: k}
        for f, n in sorted(fams.items(), key=lambda kv: (-kv[1], str(kv[0]))): slots += [(tier, f)] * n
    if not slots: slots = [(t, None) for t in (1, 2, 3)][:max(count, 1)]   # no movie data: plain tiers
    return slots

def plan(count, upcoming, owned, features, seasonal, history, ads=(), ad_intros=(), coming=(), movies=(), seen=None):
    used, shows = set(), []
    for i, (tier, fam) in enumerate(slots_for(count, movies)):
        cap = capped(tier)
        segs = []
        if ads and random.random() < AD_CHANCE:      # ad block: intermission header + 2-3 snack bar spots
            intro = pick([{"path": p, "name": os.path.basename(p), "rating": "G"} for p in ad_intros], used, history, want=cap) if ad_intros else None
            segs.append(("adintro", intro or {"path": None, "name": "Refreshment Time", "rating": "G"}))
            pool = [{"path": p, "name": os.path.basename(p), "rating": "G"} for p in ads]
            for _ in range(random.randint(*AD_BLOCK)):
                a = pick(pool, used, history, want=cap)
                if a and all(a["path"] != x["path"] for _k, x in segs): segs.append(("ad", a))
        u = pick_trailer(upcoming, tier, fam, used, history, seen, reuse=False)
        o = pick_trailer(owned, tier, fam, used, history, seen)
        o2 = None if u else pick_trailer(owned, tier, fam, used, history, seen, exclude={o["name"]} if o else ())   # out of fitting upcoming: two from the collection
        if o2 and o and o2["path"] == o["path"]: o2 = None
        if (u or o) and coming and random.random() < COMING_CHANCE:
            c = pick([{"path": p, "name": os.path.basename(p), "rating": "G"} for p in coming], used, history, want=cap)
            if c: segs.append(("coming", c))
        if u: segs.append(("upcoming", u))
        if o2: segs.append(("owned", o2))
        if o: segs.append(("owned", o))
        f = None
        if seasonal and (i % 2 == 0 or not features) and SEASONAL_LVL <= tier:   # each seasonal clip at most once a night
            f = pick([{"path": p, "name": os.path.basename(p), "rating": RATINGS[SEASONAL_LVL]} for p in seasonal], used, history, reuse=False)
        if not f:
            f = pick([{"path": p, "name": os.path.basename(p), "rating": "G"} for p in features], used, history, want=cap)
        if f: segs.append(("feature", f))
        levels = [eff_lvl(s[1]) for s in segs] or [0]
        shows.append({"rating": RATINGS[max(levels)], "segs": segs, "tier": tier, "family": fam, "movies": set(),
                      "genres": sorted({g for _k, s in segs for g in s.get("genres", [])})})
    return shows

def assign_movies(shows, movies):
    """Tag each movie onto the preshows of its own tier (nearest lower tier if it has none)
    that share a genre family, never one carrying its own trailer if there's another choice."""
    by_tier = {}
    for i, s in enumerate(shows): by_tier.setdefault(s["tier"], []).append(i)
    untagged = 0
    for m in movies:
        tiers = [t for t in by_tier if t <= tier_of(m)]
        if not tiers: untagged += 1; continue
        ml = lvl(m.get("rating"))
        cand = [i for i in by_tier[max(tiers)] if ml is None or lvl(shows[i]["rating"]) <= ml]
        if not cand: untagged += 1; continue
        own = {i for i in cand if any(k == "owned" and it["name"] == m["name"] for k, it in shows[i]["segs"])}
        mf = families(m)
        chosen = ([i for i in cand if shows[i]["family"] in mf and i not in own]
                  or [i for i in cand if i not in own] or cand)
        for i in chosen: shows[i]["movies"].add(m["name"])
    return untagged

# ---------------------------------------------------------------- per-account repeats
def ensure_cinema_mode(dry):
    """Cinema Mode feature-preroll rules: 1) Name (preshow tagged with the movie's title),
    2) Genre (movies added since the last build), then the plugin's random fallback.
    Returns the preshow library id."""
    plugins = jf_api("/Plugins")
    cm = next((p for p in plugins or [] if isinstance(p, dict) and p.get("Name") == "Cinema Mode"), None)
    if not cm: log("! Cinema Mode plugin not found; title matching not configured"); return None
    cfg = jf_api(f"/Plugins/{cm['Id']}/Configuration")
    if not isinstance(cfg, dict) or "FeaturePreRollsSelections" not in cfg:
        log("! couldn't read Cinema Mode config"); return None
    keys = ("Name", "Year", "Decade", "Seasonal", "Genre", "Studios", "AllTags")
    want = [{k: k == "Name" for k in keys}, {k: k == "Genre" for k in keys}]
    have = [{k: bool(r.get(k)) for k in keys} for r in cfg.get("FeaturePreRollsSelections") or []]
    if have != want or not cfg.get("FeaturePreRollsRatingLimit"):
        if dry: log("would set Cinema Mode feature-preroll rules to Name, then Genre (+ rating limit)")
        else:
            cfg["FeaturePreRollsSelections"] = want; cfg["FeaturePreRollsRatingLimit"] = True
            code = jf_send("/Plugins/" + cm["Id"] + "/Configuration", "POST", cfg)
            log(f"set Cinema Mode feature-preroll rules to Name, then Genre: HTTP {code}")
    lib = cfg.get("FeaturePreRollsLibrary")
    return lib if lib and lib != "-" else None

def live_lineups(lineups, t):
    """The lineup of each preshow slot that was on disk at time t."""
    live = {}
    for e in lineups:
        b = parse_ts(e["built"])
        if b and b <= t and (e["idx"] not in live or e["built"] > live[e["idx"]]["built"]): live[e["idx"]] = e
    return live

def collect_seen(users, lib_id, lineups, store):
    """store: {user id: {trailer path: date seen}}. A logged preshow play counts exactly; a movie
    play with no preshow play near it counts every preshow that movie could have gotten."""
    cutoff = now_utc() - dt.timedelta(days=SEEN_DAYS)
    for u in users:
        uid, seen, plays = u["Id"], store.setdefault(u["Id"], {}), []
        j = jf_api(f"/Items?userId={uid}&ParentId={lib_id}&Recursive=true&IncludeItemTypes=Movie"
                   "&Fields=Path&EnableUserData=true&EnableImages=false") or {}
        for it in j.get("Items", []):
            t = parse_ts((it.get("UserData") or {}).get("LastPlayedDate"))
            m = re.search(r"Preshow (\d+)\.\w+$", it.get("Path") or "")
            if not t or not m or t < cutoff: continue
            plays.append(t)
            e = live_lineups(lineups, t).get(int(m.group(1)))
            for p in (e or {}).get("trailers", []): seen[p] = max(seen.get(p, ""), t.date().isoformat())
        j = jf_api(f"/Items?userId={uid}&Recursive=true&IncludeItemTypes=Movie&SortBy=DatePlayed&SortOrder=Descending"
                   "&Limit=60&Fields=Path&EnableUserData=true&EnableImages=false") or {}
        for it in j.get("Items", []):
            t = parse_ts((it.get("UserData") or {}).get("LastPlayedDate"))
            if not t or t < cutoff: continue
            if "/prerolls/" in (it.get("Path") or "") or any(abs((t - p).total_seconds()) < 4 * 3600 for p in plays): continue
            for e in live_lineups(lineups, t).values():
                if it.get("Name") in e.get("movies", ()):
                    for p in e.get("trailers", []): seen[p] = max(seen.get(p, ""), t.date().isoformat())
    day = cutoff.date().isoformat()
    return {uid: {p: d for p, d in s.items() if d >= day} for uid, s in store.items() if any(d >= day for d in s.values())}

def apply_blocks(users, shows, built_idx, store, dry):
    """Per user: block tonight's preshows holding a trailer they already saw, keeping at least one per movie."""
    slot_movies = {i: shows[i - 1]["movies"] for i in built_idx}
    for u in users:
        seen = store.get(u["Id"], {})
        overlap = {i: sum(1 for k, it in shows[i - 1]["segs"] if k in ("upcoming", "owned") and it["path"] in seen) for i in built_idx}
        blocked = {i for i, n in overlap.items() if n}
        for name in sorted({n for ms in slot_movies.values() for n in ms}):
            mine = {i for i, ms in slot_movies.items() if name in ms}
            if mine and mine <= blocked: blocked.discard(min(mine, key=lambda i: (overlap[i], i)))
        pol = u.get("Policy") or {}
        old = pol.get("BlockedTags") or []
        new = [t for t in old if not re.fullmatch(r"preshow-\d+", t)] + [f"preshow-{i:02d}" for i in sorted(blocked)]
        if sorted(new) == sorted(old): continue
        if dry: log(f"  {u['Name']}: would block {len(blocked)} preshows ({', '.join(f'{i:02d}' for i in sorted(blocked)) or 'none'})"); continue
        if not pol.get("AuthenticationProviderId"): log(f"  ! {u['Name']}: policy incomplete, skipped"); continue
        pol["BlockedTags"] = new
        code = jf_send("/Users/" + u["Id"] + "/Policy", "POST", pol)
        log(f"  {u['Name']}: {len(blocked)} preshows hidden (already-seen trailers) -> HTTP {code}")

# ---------------------------------------------------------------- rendering
class Renderer:
    def __init__(self, work_host, season):
        self.wh, self.wc = work_host, host2ct(work_host)
        for d in ("clips", "cards", "txt", "lists", "out"): os.makedirs(f"{work_host}/{d}", exist_ok=True)
        self.season = season
        self.touched = set()
        self.font = self.find_font(["DejaVuSans-Bold.ttf", "DejaVuSerif-Bold.ttf"])
        self.font_light = self.find_font(["DejaVuSans.ttf", "DejaVuSerif.ttf"]) or self.font

    def find_font(self, names):
        for n in names:
            for d in ("/usr/share/fonts/truetype/dejavu", "/usr/share/fonts/TTF", "/usr/share/fonts/dejavu"):
                p = f"{d}/{n}"
                if ctx(["test", "-f", p]).returncode == 0: return p
        return None

    def txt(self, s):
        h = hashlib.sha1(s.encode()).hexdigest()[:16]
        p = f"{self.wh}/txt/{h}.txt"
        if not os.path.exists(p): open(p, "w", encoding="utf-8").write(s)
        return f"{self.wc}/txt/{h}.txt"

    def dt(self, s, size, y, color="white", light=False, x="(w-text_w)/2"):
        f = self.font_light if light else self.font
        return (f"drawtext=fontfile='{f}':textfile='{self.txt(s)}':expansion=none:"
                f"fontsize={size}:fontcolor={color}:x={x}:y={y}")

    def cached(self, kind, key):
        h = hashlib.sha1(f"{VERSION}|{key}".encode()).hexdigest()[:20]
        host, ct = f"{self.wh}/{kind}/{h}.ts", f"{self.wc}/{kind}/{h}.ts"
        self.touched.add(host)
        if os.path.exists(host) and os.path.getsize(host) > 0:
            os.utime(host); return ct, True
        return ct, False

    def card(self, key, dur, vf, chord=None, bg="black"):
        ct, hit = self.cached("cards", key)
        if hit: return ct
        if chord:
            tones = "+".join(f"{1 / len(chord):.3f}*sin(2*PI*{f}*t)" for f in chord)
            env = f"min(t/1.2\\,1)*min(({dur}-t)/1.0\\,1)"
            asrc = f"aevalsrc=0.35*({tones})*{env}|0.35*({tones})*{env}:s=48000:d={dur}"
        else:
            asrc = f"anullsrc=r=48000:cl=stereo:d={dur}"
        fc = (f"[0:v]{vf},fade=t=in:st=0:d={FADE_S},fade=t=out:st={dur - FADE_S}:d={FADE_S}[v];"
              f"[1:a]aformat=channel_layouts=5.1[a]")
        ok = ffmpeg(["-f", "lavfi", "-i", f"color=c={bg}:s=1920x1080:r=24:d={dur}", "-f", "lavfi", "-i", asrc,
                     "-filter_complex", fc, "-map", "[v]", "-map", "[a]", "-t", str(dur)] + ENC + [ct], f"card {key[:40]}")
        return ct if ok else None

    def logo_card(self):
        sub, accent, chord = ("PRESENTS", GOLD, (261.63, 329.63, 392.0, 523.25))
        if self.season: sub, accent, chord = SEASONS[self.season]
        a, b = THEATER
        vf = ",".join([
            "noise=alls=6:allf=t", "vignette=PI/4",
            f"drawbox=x=460:y=360:w=1000:h=4:color={accent}:t=fill",
            self.dt(a, 120, 400, GOLD),
            self.dt(" ".join(b), 64, 560, GOLD),
            f"drawbox=x=460:y=680:w=1000:h=4:color={accent}:t=fill",
            self.dt(sub, 36, 730, accent, light=True),
        ])
        return self.card(f"logo|{a}|{b}|{sub}|{accent}", 6, vf, chord)

    def refreshment_card(self):
        accent = SEASONS[self.season][1] if self.season else GOLD
        vf = ",".join(["noise=alls=6:allf=t", "vignette=PI/4",
                       self.dt("IT'S REFRESHMENT TIME!", 96, 400, GOLD),
                       f"drawbox=x=560:y=545:w=800:h=3:color={accent}:t=fill",
                       self.dt("visit our snack bar", 44, 590, "white", light=True)])
        return self.card(f"refresh|{accent}", 4, vf, (261.63, 329.63, 392.0))

    def feature_card(self):
        accent = SEASONS[self.season][1] if self.season else GOLD
        vf = ",".join(["noise=alls=6:allf=t", "vignette=PI/4",
                       self.dt("OUR FEATURE PRESENTATION", 92, 430, "white"),
                       f"drawbox=x=560:y=575:w=800:h=3:color={accent}:t=fill",
                       self.dt("please silence your phones", 38, 620, "0xbbbbbb", light=True)])
        return self.card(f"feature|{accent}", 4.5, vf, (196.0, 246.94, 293.66))

    def rating_card(self, kind, item):
        L = lvl(item.get("rating"))
        restricted = L is not None and L >= 3
        bg = "0x8a1010" if restricted else "0x14692b"
        band = "RESTRICTED AUDIENCES ONLY" if restricted else ("ALL AUDIENCES" if L == 0 else "APPROPRIATE AUDIENCES")
        box = f"RATED {RATINGS[L]}" if L is not None else "NOT YET RATED"
        label = "COMING SOON" if kind == "upcoming" else "FROM OUR COLLECTION"
        title = re.sub(r"\s*\(\d{4}\)$", "", item["name"])
        title = (title[:46] + "...") if len(title) > 49 else title
        vf = ",".join([
            self.dt(label, 34, 150, "white@0.75", light=True),
            self.dt("THE FOLLOWING PREVIEW HAS BEEN APPROVED FOR", 46, 260),
            self.dt(band, 72, 330),
            "drawbox=x=460:y=470:w=1000:h=260:color=white:t=6",
            self.dt(box, 110 if L is not None else 96, 545),
            self.dt(title.upper(), 44, 800),
            self.dt(" ".join(THEATER), 28, 990, "white@0.6", light=True),
        ])
        return self.card(f"rating|{kind}|{box}|{band}|{title}", 4, vf, bg=bg)

    def clip(self, ct_src):
        host = ct2host(ct_src)
        try: st = os.stat(host); stamp = f"{st.st_mtime_ns}|{st.st_size}"
        except OSError: stamp = "?"
        ct, hit = self.cached("clips", f"{ct_src}|{stamp}|{MAX_CLIP_S}")
        if hit: return ct
        dur, has_audio, t0 = probe(ct_src)
        if not dur: log(f"  ! can't probe {ct_src}"); return None
        dur = min(dur, MAX_CLIP_S)
        fo = max(dur - FADE_S, 0)
        vf = (f"scale=1920:1080:force_original_aspect_ratio=decrease,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black,"
              f"setsar=1,fps=24,format=yuv420p,fade=t=in:st=0:d={FADE_S},fade=t=out:st={fo:.3f}:d={FADE_S}")
        # ffmpeg already zeroes the file's start; async+first_pts=0 turns a late-starting audio track into real silence
        af = (f"aresample=48000:async=1:first_pts=0,aformat=channel_layouts=5.1,loudnorm=I=-20:TP=-2:LRA=11,aresample=48000,"
              f"afade=t=in:d={FADE_S},afade=t=out:st={fo:.3f}:d={FADE_S},apad")
        inputs = ["-i", ct_src]
        a_in = "0:a:0"
        if not has_audio:
            inputs += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=5.1"]; a_in = "1:a"
        ok = ffmpeg(inputs + ["-filter_complex", f"[0:v:0]{vf}[v];[{a_in}]{af}[a]", "-map", "[v]", "-map", "[a]",
                              "-t", f"{dur:.3f}"] + ENC + [ct], os.path.basename(ct_src))
        return ct if ok else None

    def build(self, idx, show):
        parts = [self.logo_card()]
        for kind, item in show["segs"]:
            log(f"  {kind:8} {item['name']}  [{item.get('rating') or 'unrated'}]")
            if kind == "adintro" and not item["path"]:
                parts.append(self.refreshment_card()); continue
            c = self.clip(item["path"])
            if not c: continue
            if kind in ("upcoming", "owned"): parts.append(self.rating_card(kind, item))
            parts.append(c)
        parts.append(self.feature_card())
        parts = [p for p in parts if p]
        lst = f"{self.wh}/lists/{idx:02d}.txt"
        open(lst, "w").write("".join(f"file '{p}'\n" for p in parts))
        base = f"Preshow {idx:02d}"
        tmp_ct = f"{self.wc}/out/{base}.mp4"
        if not ffmpeg(["-f", "concat", "-safe", "0", "-i", host2ct(lst), "-map", "0", "-c", "copy",
                       "-movflags", "+faststart", "-f", "mp4", tmp_ct], f"concat {base}"):
            return None
        files = {".mp4": ct2host(tmp_ct)}
        p = self.poster(idx, show)
        if p: files["-poster.jpg"] = p
        logo = self.logo_card()
        if logo and ffmpeg(["-ss", "3", "-i", logo, "-frames:v", "1", "-q:v", "3", f"{self.wc}/out/{base}-fanart.jpg"], "fanart"):
            files["-fanart.jpg"] = f"{self.wh}/out/{base}-fanart.jpg"
        return base, files

    def poster(self, idx, show):
        """2:3 poster: theater branding, program number, rating, and tonight's lineup."""
        accent = SEASONS[self.season][1] if self.season else GOLD
        L = lvl(show["rating"]) or 0
        badge = "0x8a1010" if L >= 3 else "0x14692b"
        a, b = THEATER
        f = [f"noise=alls=6:allf=t", "vignette=PI/5",
             self.dt(f"{a} {b}", 34, 90, GOLD, light=True),
             f"drawbox=x=150:y=150:w=700:h=3:color={accent}:t=fill",
             self.dt("THE PRESHOW", 96, 230, "white"),
             self.dt(f"PROGRAM No. {idx:02d}", 46, 360, GOLD),
             f"drawbox=x=310:y=450:w=380:h=90:color={badge}:t=fill",
             self.dt(f"RATED {show['rating']}", 44, 472, "white"),
             f"drawbox=x=150:y=600:w=700:h=3:color={accent}:t=fill",
             self.dt("TONIGHT'S PROGRAM", 34, 640, accent, light=True)]
        y = 720
        n_ads = sum(1 for k, _i in show["segs"] if k == "ad")
        segs = [(k, it) for k, it in show["segs"] if k not in ("ad", "adintro", "coming")]
        if n_ads: segs.insert(0, ("ad", {"name": f"{n_ads} vintage snack bar spots"}))
        for kind, item in segs:
            label = {"ad": "A WORD FROM OUR SPONSORS", "upcoming": "COMING SOON", "owned": "FROM THE COLLECTION", "feature": "FEATURE INTRODUCTION"}[kind]
            name = clean_name(item["name"])
            name = (name[:27] + "...") if len(name) > 30 else name
            f += [self.dt(label, 28, y, GOLD, light=True), self.dt(name, 44, y + 42, "white")]
            y += 150
        f.append(self.dt("PLEASE SILENCE YOUR PHONES", 26, 1400, "0x999999", light=True))
        out = f"{self.wc}/out/Preshow {idx:02d}-poster.jpg"
        ok = ffmpeg(["-f", "lavfi", "-i", "color=c=0x0d0b0a:s=1000x1500:d=1", "-vf", ",".join(f),
                     "-frames:v", "1", "-q:v", "3", out], "poster")
        return ct2host(out) if ok else None

    def prune(self, days=10):
        cutoff = time.time() - days * 86400
        for kind in ("clips", "cards"):
            d = f"{self.wh}/{kind}"
            for n in os.listdir(d):
                p = f"{d}/{n}"
                if p not in self.touched and os.path.getmtime(p) < cutoff: os.remove(p)

def clean_name(n):
    """'THX Wings (1983) Sound Logo Trailer [5.1] [4K] [FTD-1515].mp4' -> 'THX Wings Sound Logo Trailer'"""
    n = re.sub(r"\.(mp4|mkv|webm|mov|m4v)$", "", n, flags=re.I)
    n = re.sub(r"\[[^\]]*\]|\((19|20)\d\d\)|\(?\b(19|20)\d\d\s*-\s*((19|20)\d\d|Present)\b\)?|\s-\s(19|20)\d\d\b", "", n, flags=re.I)
    n = re.sub(r"\b(Scope|Flat) Version\b|\bUpdate\b|\(PG version\)", "", n, flags=re.I)
    n = re.sub(r"\((19|20)\d0s\)|\(unknown year\)", "", n, flags=re.I)
    n = re.split(r"\s+[｜|–]\s+|\s+-\s+(?=Regal|Dolby|35mm|HD)", n)[0]
    n = re.sub(r"\b(HD|4K|UltraHD|High Quality|HIGH QUALITY|1080p|720p)\b", "", n)
    n = n.replace("：", ":").replace("＂", '"')
    return re.sub(r"\s{2,}", " ", n).strip(" -:")

def write_nfo(path, idx, show, season):
    def esc(s): return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    labels = {"ad": "From Our Sponsors", "upcoming": "Coming Soon", "owned": "From the Collection", "feature": "Feature Introduction"}
    lineup = " · ".join(f"{labels[k]}: {clean_name(i['name'])}" + (f" ({i['rating']})" if k in ("upcoming", "owned") and i.get("rating") else "")
                        for k, i in show["segs"] if k not in ("adintro", "coming"))
    genres = "".join(f"  <genre>{esc(g)}</genre>\n" for g in show["genres"])
    genres += "".join(f"  <tag>{esc(t)}</tag>\n" for t in [f"preshow-{idx:02d}"] + sorted(show.get("movies", ())))
    title = f"The Preshow · Program No. {idx:02d}"
    open(path, "w", encoding="utf-8").write(
        '<?xml version="1.0" encoding="utf-8" standalone="yes"?>\n<movie>\n'
        f"  <title>{esc(title)}</title>\n  <sorttitle>Preshow {idx:02d}</sorttitle>\n"
        f"  <mpaa>{show['rating']}</mpaa>\n  <studio>{esc(' '.join(THEATER).title())}</studio>\n"
        f"  <tagline>Tonight's program, before the feature.</tagline>\n"
        f"  <plot>{esc(lineup)}</plot>\n  <tag>preshow</tag>\n{genres}"
        f"  <year>{dt.date.today().year}</year>\n</movie>\n")

def refresh_jellyfin(ct_out):
    """Make Jellyfin re-read every preshow's NFO, poster and backdrop (titles/ratings change nightly)."""
    jf_api("/Library/Media/Updated", "POST", {"Updates": [{"Path": ct_out, "UpdateType": "Modified"}]})
    j = jf_api("/Items?Recursive=true&IncludeItemTypes=Movie&Fields=Path&EnableImages=false") or {}
    items = [i for i in j.get("Items", []) if (i.get("Path") or "").startswith(ct_out + "/")]
    for it in items:
        jf_api(f"/Items/{it['Id']}/Refresh?metadataRefreshMode=FullRefresh&imageRefreshMode=FullRefresh"
               "&replaceAllMetadata=true&replaceAllImages=true", "POST", {})
    log(f"asked Jellyfin to refresh {len(items)} preshow items")

# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--count", type=int, default=COUNT)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--season", help="force a season theme: " + ", ".join(SEASONS))
    ap.add_argument("--seed", type=int)
    args = ap.parse_args()
    if args.seed is not None: random.seed(args.seed)

    out_host = f"{HOST_MEDIA}/{OUT_DIR}"
    work = f"{out_host}/.work"
    os.makedirs(work, exist_ok=True)
    open(f"{work}/.ignore", "a").close()            # keep Jellyfin out of the work folder
    lock = open(f"{work}/lock", "w")
    try: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError: log("another run is in progress; exiting"); return 1

    season = current_season(args.season)
    upcoming, owned, features, folder_clips, movies = inventory()
    seasonal = folder_clips(f"{SEASONAL_DIR}/{season}") if season else []
    ads = folder_clips(ADS_DIR) + (folder_clips(f"{ADS_DIR}/{season}") if season else [])
    ad_intros = folder_clips(f"{ADS_DIR}/intro")
    coming = folder_clips(COMING_DIR)
    log(f"inventory: {len(upcoming)} upcoming, {len(owned)} owned, {len(features)} feature, "
        f"{len(seasonal)} seasonal, {len(ads)} ads ({season or 'no season'})")

    hist_path = f"{work}/history.json"
    history = json.load(open(hist_path)) if os.path.exists(hist_path) else {}
    lineups_path, seen_path = f"{work}/lineups.json", f"{work}/seen.json"
    lineups, store = load_json(lineups_path, []), load_json(seen_path, {})
    mock = bool(os.environ.get("PRESHOW_MOCK_API"))
    users = [] if mock or not PER_USER else [u for u in (jf_api("/Users") or []) if isinstance(u, dict) and u.get("Id")]
    lib_id = None if mock else ensure_cinema_mode(args.dry_run)
    if users and lib_id: store = collect_seen(users, lib_id, lineups, store)
    seen_counts = {}
    for s in store.values():
        for p in s: seen_counts[p] = seen_counts.get(p, 0) + 1
    log(f"{len(movies)} movies; {len(seen_counts)} trailers seen recently across {len(store)} accounts")
    shows = plan(args.count, upcoming, owned, features, seasonal, history, ads, ad_intros, coming, movies, seen_counts)
    untagged = assign_movies(shows, movies)
    if untagged: log(f"{untagged} movies have no preshow in their tier (Cinema Mode genre/random fallback)")

    if args.dry_run:
        for i, s in enumerate(shows, 1):
            print(f"Preshow {i:02d} [{s['rating']}] tier {RATINGS[s['tier']]} / {s['family'] or 'any'}: {len(s['movies'])} movies")
            for k, it in s["segs"]: print(f"   {k:8} {it['name']}  [{it.get('rating') or 'unrated'}]")
        if users: apply_blocks(users, shows, list(range(1, len(shows) + 1)), store, True)
        return 0

    R = Renderer(work, season)
    if not R.font: log("! no DejaVu font found in the container"); return 1
    today = dt.date.today().isoformat()
    built = []
    for i, s in enumerate(shows, 1):
        log(f"Preshow {i:02d} [{s['rating']}] {RATINGS[s['tier']]}/{s['family'] or 'any'} for {len(s['movies'])} movies")
        res = R.build(i, s)
        if not res: continue
        base, files = res
        for suffix, tmp_host in files.items():       # rename; players holding the old file keep it
            shutil.move(tmp_host, f"{out_host}/{base}{suffix}")
        write_nfo(f"{out_host}/{base}.nfo", i, s, season)
        built.append(base)
        lineups.append({"idx": i, "built": now_utc().isoformat(), "movies": sorted(s["movies"]),
                        "trailers": [it["path"] for k, it in s["segs"] if k in ("upcoming", "owned")]})
        for _k, it in s["segs"]:
            if it.get("path"): history[it["path"]] = today
    # drop leftovers from a previous, larger count
    for n in os.listdir(out_host):
        m = re.match(r"Preshow (\d+)(\.mp4|\.nfo|-poster\.jpg|-fanart\.jpg)$", n)
        if m and int(m.group(1)) > args.count: os.remove(f"{out_host}/{n}")
    json.dump({k: v for k, v in history.items() if v >= (dt.date.today() - dt.timedelta(days=30)).isoformat()},
              open(hist_path, "w"), indent=0)
    keep_from = (now_utc() - dt.timedelta(days=SEEN_DAYS + 5)).isoformat()
    json.dump([e for e in lineups if e["built"] >= keep_from], open(lineups_path, "w"))
    json.dump(store, open(seen_path, "w"))
    if users:
        apply_blocks(users, shows, [int(b.split()[-1]) for b in built], store, False)
    R.prune()
    if not os.environ.get("PRESHOW_MOCK_API"):
        refresh_jellyfin(host2ct(out_host))
    log(f"done: {len(built)}/{len(shows)} preshows built")
    return 0 if built else 1

if __name__ == "__main__":
    sys.exit(main())
