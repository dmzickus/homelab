#!/usr/bin/env bash
# Nightly Immich photo backup: local restic repo (200 GB HDD) + Google Drive (rclone).
# Cron: 30 2 * * *  (after Immich's own 02:00 DB dump; before the 03:30 busy window)
# Log:    ~/logs/backup-photos.log      Status: ~/logs/backup-status.json (read by the 7:09 ops report)
set -uo pipefail

set -a; . "$HOME/.arr.env"; set +a          # RESTIC_PASSWORD

HDD=/srv/dev-disk-by-uuid-ada83e07-3f60-42c9-938e-e91687231fb5
SRC=/srv/mergerfs/pool/data/media/photos
CACHE=$HDD/cache/restic
LOCAL_REPO=$HDD/restic/photos
CLOUD_REPO=rclone:gdrive:backups/nas-vm/photos
CLOUD_BUDGET_GB=200
LOG=$HOME/logs/backup-photos.log
STATUS=$HOME/logs/backup-status.json
DOW=$(date +%u)                                # 6 = Saturday → integrity checks

mkdir -p "$HOME/logs" "$CACHE"
exec 9>/tmp/backup-photos.lock
flock -n 9 || { echo "== $(date) another backup run is active, skipping" >>"$LOG"; exit 0; }
exec >>"$LOG" 2>&1
echo "== $(date) nightly photo backup"

R() { restic -r "$1" --cache-dir "$CACHE" "${@:2}"; }
declare -A RES

# Sanity: pool mounted and Immich's DB dump is fresh (< 26 h)
if ! mountpoint -q /srv/mergerfs/pool || [ ! -d "$SRC/library" ]; then
  echo "ERROR: pool not mounted or $SRC/library missing — aborting so we don't snapshot an empty dir"
  printf '{"time":"%s","ok":false,"error":"source missing"}\n' "$(date -Is)" >"$STATUS"; exit 1
fi
DUMP=$(find "$SRC/backups" -name 'immich-db-backup-*.sql.gz' -mmin -1560 | sort | tail -1)
[ -n "$DUMP" ] && DUMP_OK=true || { DUMP_OK=false; echo "WARN: no Immich DB dump newer than 26h"; }

for NAME in local cloud; do
  [ $NAME = local ] && REPO=$LOCAL_REPO || REPO=$CLOUD_REPO
  echo "-- $NAME: backup"
  if R "$REPO" backup "$SRC" --exclude "$SRC/thumbs" --exclude "$SRC/encoded-video" \
        --tag photos --tag nightly --no-scan -q; then
    echo "-- $NAME: forget/prune (7d / 4w / 12m)"
    R "$REPO" forget --tag photos --keep-daily 7 --keep-weekly 4 --keep-monthly 12 --prune -q \
      && RES[$NAME]=ok || RES[$NAME]=prune_failed
    if [ "$DOW" = 6 ]; then
      [ $NAME = local ] && SUBSET=10% || SUBSET=2%
      echo "-- $NAME: weekly check (read $SUBSET of data)"
      R "$REPO" check --read-data-subset=$SUBSET -q || RES[$NAME]=check_failed
    fi
  else
    RES[$NAME]=backup_failed
  fi
  echo "-- $NAME: ${RES[$NAME]}"
done

LOCAL_GB=$(du -sBG "$LOCAL_REPO" 2>/dev/null | tr -dc 0-9)
CLOUD_GB=$(rclone size --json gdrive:backups/nas-vm/photos 2>/dev/null | python3 -c 'import sys,json;print(round(json.load(sys.stdin)["bytes"]/1e9,1))' 2>/dev/null || echo null)
SNAP=$(R "$LOCAL_REPO" snapshots --latest 1 --json -q 2>/dev/null | python3 -c 'import sys,json;s=json.load(sys.stdin);print(s[-1]["short_id"] if s else "")' 2>/dev/null)
OVER=false; [ "$CLOUD_GB" != null ] && python3 -c "import sys;sys.exit(0 if $CLOUD_GB>$CLOUD_BUDGET_GB*0.8 else 1)" && OVER=true
OK=false; [ "${RES[local]}" = ok ] && [ "${RES[cloud]}" = ok ] && $DUMP_OK && OK=true

cat >"$STATUS" <<EOF
{"time":"$(date -Is)","ok":$OK,"local":"${RES[local]}","cloud":"${RES[cloud]}",
 "immich_db_dump_fresh":$DUMP_OK,"latest_local_snapshot":"$SNAP",
 "local_repo_gb":${LOCAL_GB:-null},"cloud_repo_gb":$CLOUD_GB,"cloud_budget_gb":$CLOUD_BUDGET_GB,"cloud_over_80pct":$OVER,
 "weekly_check_ran":$([ "$DOW" = 6 ] && echo true || echo false)}
EOF
echo "== $(date) done ok=$OK local=${RES[local]} cloud=${RES[cloud]}"
$OK
