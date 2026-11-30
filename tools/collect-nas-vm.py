#!/usr/bin/env python3
"""Re-run any time to refresh the repos from the live machine.
Collect public-safe homelab files from nas-vm into two git repos (no .bak, no secrets, no download chain)."""
import os, re, shutil, subprocess, sys
HOME = os.path.expanduser("~")
DROP_SERVICES = {"flaresolverr-home","jackett","gluetun","qbittorrent","sonarr","radarr","lidarr","bazarr",
                 "prowlarr","flaresolverr","romarr","cleanuparr","houndarr"}
SECRET_KEY = re.compile(r'^(\s*-?\s*)([A-Z0-9_]*(?:PASSWORD|SECRET|TOKEN|APIKEY|API_KEY|PRIVATE_KEY|PRESHARED_KEY)[A-Z0-9_]*)(\s*[:=]\s*)(.+?)\s*$')
SENSITIVE = re.compile(r'jackett|indexer|torrent|qbit|prowlarr|gluetun|tracker', re.I)
# Words that must never be published (site/provider names). Kept OUTSIDE the repo, one regex per line.
BLOCKFILE = os.path.expanduser("~/.config/publish-blocklist")
BLOCK = [re.compile(l.strip(), re.I) for l in open(BLOCKFILE) if l.strip() and not l.startswith("#")] if os.path.exists(BLOCKFILE) else []

def scrub_secrets(text):
    out = []
    for line in text.splitlines():
        m = SECRET_KEY.match(line)
        if m and not m.group(4).strip('"\'').startswith("${"):
            line = f"{m.group(1)}{m.group(2)}{m.group(3)}${{{m.group(2)}}}"
        out.append(line)
    return "\n".join(out) + "\n"

def filter_compose(text):
    lines = text.splitlines(); out = []; i = 0; in_services = False; pending = []
    while i < len(lines):
        l = lines[i]
        if re.match(r'^services:\s*$', l): in_services = True; out.append(l); i += 1; continue
        if in_services and re.match(r'^\S', l) and not l.startswith('#'): in_services = False
        if in_services and re.match(r'^  #', l): pending.append(l); i += 1; continue
        m = re.match(r'^  ([A-Za-z0-9_.-]+):\s*$', l) if in_services else None
        if m:
            j = i + 1
            while j < len(lines) and not re.match(r'^  [A-Za-z0-9_.-]+:\s*$', lines[j]) and not re.match(r'^  #', lines[j]) and not re.match(r'^\S', lines[j]): j += 1
            if m.group(1) not in DROP_SERVICES: out += pending + lines[i:j]
            pending = []; i = j; continue
        out += pending; pending = []; out.append(l); i += 1
    out += pending
    out = [l for l in out if not (l.lstrip().startswith('#') and SENSITIVE.search(l))]
    t = "\n".join(out) + "\n"
    t = re.sub(r'\n{3,}', '\n\n', t)
    return t

def env_example(*texts):
    vs = sorted({v for t in texts for v in re.findall(r'\$\{([A-Z0-9_]+)(?::?-[^}]*)?\}', t)})
    return "# Copy to .env and fill in\n" + "".join(f"{v}=\n" for v in vs)

PY_SECRET = re.compile(r'^(\s*)([A-Za-z0-9_]*(?:PASSWORD|SECRET|TOKEN|APIKEY|API_KEY|password|secret|token|apikey|api_key)[A-Za-z0-9_]*)(\s*=\s*)(["\'])([^"\']{6,})\4(.*)$')
def scrub_py(text):
    out = []
    for line in text.splitlines():
        m = PY_SECRET.match(line)
        if m: line = f'{m.group(1)}{m.group(2)}{m.group(3)}os.environ.get("{m.group(2).upper()}", ""){m.group(6)}'
        out.append(line)
    t = "\n".join(out) + "\n"
    if "os.environ" in t and not re.search(r'^import os|^import .*\bos\b', t, re.M):
        t = re.sub(r'\A(#![^\n]*\n)?', lambda m: (m.group(1) or "") + "import os\n", t, count=1)
    return t

def copy(src, dst, scrub=True):
    if not os.path.isfile(src): print("  missing:", src); return
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    t = open(src, errors="replace").read()
    if scrub: t = scrub_py(t) if src.endswith(".py") else scrub_secrets(t)
    open(dst, "w").write(t)
    shutil.copymode(src, dst)

if len(sys.argv) != 3: sys.exit("usage: collect-nas-vm.py <homelab clone> <homelab-ops clone>")
H, O = (os.path.abspath(os.path.expanduser(a)) for a in sys.argv[1:3])
# regenerate only the parts this script owns
shutil.rmtree(f"{H}/nas-vm", ignore_errors=True)
for d in ("server", "scripts"): shutil.rmtree(f"{O}/{d}", ignore_errors=True)

# ---- homelab: media stack
c = filter_compose(open("/opt/media-stack/compose.yaml").read())
c = scrub_secrets(c)
os.makedirs(f"{H}/nas-vm/media-stack", exist_ok=True)
open(f"{H}/nas-vm/media-stack/compose.yaml","w").write(c)
open(f"{H}/nas-vm/media-stack/.env.example","w").write(env_example(c))
for f in ["preshow.py","preroll-review"]: copy(f"/opt/media-stack/bin/{f}", f"{H}/nas-vm/media-stack/bin/{f}")
if os.path.isdir("/opt/media-stack/ytdlp"):
    for f in os.listdir("/opt/media-stack/ytdlp"):
        if f.endswith(".conf"): copy(f"/opt/media-stack/ytdlp/{f}", f"{H}/nas-vm/media-stack/ytdlp/{f}")
# scripts: everything in ~/bin and ~ *.py/*.sh except .bak, ops, and download-chain scripts
cands = [f"{HOME}/bin/{f}" for f in os.listdir(f"{HOME}/bin")] + [f"{HOME}/{f}" for f in os.listdir(HOME) if re.search(r'\.(py|sh)$', f) and not f.startswith("install")]
skipped = []
for p in sorted(cands):
    n = os.path.basename(p)
    if ".bak" in n or not os.path.isfile(p): continue
    if n.startswith("ops") : copy(p, f"{O}/scripts/{n}"); continue
    body = open(p, errors="replace").read()
    if SENSITIVE.search(n) or SENSITIVE.search(body) or re.search(r'scanbox|couch|defender', n + body, re.I) or n.startswith(("lidarr","spotify-to-lidarr")):
        skipped.append(n); continue
    copy(p, f"{H}/nas-vm/scripts/{n}")
# ---- homelab-ops
def sanitize_policy(text):
    out, skip = [], False
    for l in text.splitlines():
        if l.startswith("#"): skip = bool(re.search(r'indexer|download|torrent|games? pipeline|couchbox|media cleanup|self-maintenance', l, re.I))
        if skip or SENSITIVE.search(l) or re.search(r'games pipeline|scanbox', l, re.I) or any(b.search(l) for b in BLOCK): continue
        out.append(l)
    return "\n".join(out) + "\n"

for f in ["collect.py","runner.py","compose.yaml","server/Dockerfile","server/requirements.txt","server/server.py","server/stack.py"]:
    copy(f"/opt/ops/{f}", f"{O}/{f}")
if os.path.isfile("/opt/ops/POLICY.md"):
    open(f"{O}/POLICY.md","w").write(sanitize_policy(open("/opt/ops/POLICY.md").read()))
oc = "".join(open(f"{O}/{f}").read() for f in ["compose.yaml"] if os.path.exists(f"{O}/{f}"))
open(f"{O}/.env.example","w").write(env_example(oc))
open(f"{O}/.gitignore","w").write(".env\nkeys/\nstate/\nactions/\n__pycache__/\n*.bak*\n")
print("Skipped (download chain):", ", ".join(skipped) or "none")
print("Dropped compose services:", ", ".join(sorted(DROP_SERVICES)))
# review aids
for repo in (H, O):
    hits = subprocess.run(["grep","-rnEo",r"([0-9]{1,3}\.){3}[0-9]{1,3}|[a-z0-9-]+\.(duckdns\.org|ts\.net|spotty-connection\.fun)",repo],capture_output=True,text=True).stdout
    print(f"\n== review {os.path.basename(repo)}: IPs/hostnames/sources found (edit if you want them hidden)")
    print("\n".join(sorted(set(hits.splitlines())))[:4000] or "  none")

bad = []
for repo in (H, O):
    for root, dirs, files in os.walk(repo):
        if ".git" in root.split(os.sep): continue
        for fn in files:
            p = os.path.join(root, fn)
            for i, l in enumerate(open(p, errors="replace"), 1):
                if any(b.search(l) for b in BLOCK): bad.append(f"{p}:{i}")
if bad:
    print("\n!! BLOCKLIST HIT - not safe to publish:\n" + "\n".join(bad)); sys.exit(2)
print("\nblocklist check: clean (%d patterns)" % len(BLOCK))
