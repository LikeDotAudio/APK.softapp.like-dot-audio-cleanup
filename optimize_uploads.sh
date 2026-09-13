#!/bin/bash
# Part of the APK.audio project — http://APK.audio — made by Anthony Kuzub
# MIT Licence. Free, for everyone, for ever. Full text in LICENSE at the root.
# Force every WordPress image under a hard 1 MB cap, in place, DB-safe:
#   - filenames, extensions, and paths are NEVER changed
#   - ORIGINALS (non-thumbnail) may be downscaled to <=2560px, then further if needed
#   - THUMBNAILS (-WxH / -scaled) keep their exact pixel dimensions; only recompressed
#   - every file is backed up before it is touched; result kept only if smaller
set -uo pipefail

ROOT='/home/anthony/Downloads/2026-07-01_00-00-04_J3F2JUIN01_FILE-WPPLUGIN/wp-content/uploads'
BACKUP='/home/anthony/Downloads/2026-07-01_00-00-04_J3F2JUIN01_FILE-WPPLUGIN/wp-content/uploads_ORIGINAL_backup'
LIST='/tmp/claude-1000/over1mb.txt'        # all images >1MB (originals + thumbnails)
LOG="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/optimize_log.tsv"
CAP=1048576                                 # 1 MB hard cap (bytes)
MAXDIM=2560                                 # max long edge for ORIGINALS
DRYRUN="${1:-}"

mkdir -p "$BACKUP"
printf 'path\tkind\tbefore\tafter\tsaved_pct\tstatus\n' > "$LOG"
tot_b=0; tot_a=0; n=0; warn=0; skipped=0

is_thumb() { [[ "$1" =~ -[0-9]+x[0-9]+\.[^.]+$ || "$1" =~ -scaled\.[^.]+$ ]]; }
sz() { stat -c %s "$1"; }

# Squeeze a PNG under $CAP. $2=1 if original (downscaling allowed).
png_to_cap() {
  local f="$1" orig="$2"
  if command -v pngquant >/dev/null 2>&1; then
    local q
    for q in 65-90 45-80 30-65 20-50; do
      pngquant --quality="$q" --strip --force --speed 1 --output "$f.q" "$f" 2>/dev/null && mv "$f.q" "$f" || rm -f "$f.q"
      [ "$(sz "$f")" -le "$CAP" ] && return 0
    done
  else
    local c
    for c in 256 128 64; do
      convert "$f" -strip -colors "$c" "PNG8:$f.q" 2>/dev/null && mv "$f.q" "$f" || rm -f "$f.q"
      [ "$(sz "$f")" -le "$CAP" ] && return 0
    done
  fi
  # Still over cap: only originals may be downscaled further
  if [ "$orig" = 1 ]; then
    local w
    while [ "$(sz "$f")" -gt "$CAP" ]; do
      w=$(identify -format '%w' "$f[0]" 2>/dev/null); [ -z "$w" ] && break
      [ "$w" -le 400 ] && break
      convert "$f" -resize '85%' "$f" 2>/dev/null
      command -v pngquant >/dev/null 2>&1 && { pngquant --quality=40-80 --strip --force --output "$f.q" "$f" 2>/dev/null && mv "$f.q" "$f" || rm -f "$f.q"; }
    done
  fi
  [ "$(sz "$f")" -le "$CAP" ]
}

while IFS= read -r src; do
  [ -f "$src" ] || continue
  rel="${src#"$ROOT"/}"
  base="$(basename "$src")"
  ext="${src##*.}"; ext="${ext,,}"
  if is_thumb "$base"; then kind=thumb; orig=0; else kind=orig; orig=1; fi

  case "$ext" in
    jpg|jpeg|png) ;;
    *) printf '%s\t%s\t%s\t%s\t0\tSKIPPED_manual\n' "$rel" "$ext" "$(sz "$src")" "$(sz "$src")" >> "$LOG"; skipped=$((skipped+1)); continue ;;
  esac

  before=$(sz "$src")
  if [ "$DRYRUN" = "--dry-run" ]; then
    printf 'WOULD %-6s %s (%d bytes)\n' "$kind" "$rel" "$before"; continue
  fi

  # backup once
  bdst="$BACKUP/$rel"; mkdir -p "$(dirname "$bdst")"
  [ -f "$bdst" ] || cp -p "$src" "$bdst"

  tmp="$src.opt.$$"; status=ok
  if [ "$ext" = png ]; then
    if [ "$orig" = 1 ]; then convert "$src[0]" -resize "${MAXDIM}x${MAXDIM}>" -strip "$tmp" 2>/dev/null
    else convert "$src[0]" -strip "$tmp" 2>/dev/null; fi
    png_to_cap "$tmp" "$orig" || status=OVER_CAP
  else
    if [ "$orig" = 1 ]; then
      convert "$src[0]" -resize "${MAXDIM}x${MAXDIM}>" -strip -interlace Plane -define jpeg:extent=1024kb "$tmp" 2>/dev/null
    else
      convert "$src[0]" -strip -interlace Plane -define jpeg:extent=1024kb "$tmp" 2>/dev/null
    fi
    # enforce cap (rare miss): drop quality further, then downscale if allowed
    q=80
    while [ -f "$tmp" ] && [ "$(sz "$tmp")" -gt "$CAP" ] && [ "$q" -ge 30 ]; do
      convert "$src[0]" ${orig:+-resize "${MAXDIM}x${MAXDIM}>"} -strip -interlace Plane -quality "$q" "$tmp" 2>/dev/null
      q=$((q-10))
    done
    [ "$(sz "$tmp")" -gt "$CAP" ] && status=OVER_CAP
  fi

  after=$(sz "$tmp")
  if [ -f "$tmp" ] && [ "$after" -lt "$before" ]; then mv "$tmp" "$src"; else rm -f "$tmp"; after=$before; fi
  [ "$status" = OVER_CAP ] && warn=$((warn+1))
  printf '%s\t%s\t%d\t%d\t%d\t%s\n' "$rel" "$kind" "$before" "$after" "$((100-100*after/before))" "$status" >> "$LOG"
  tot_b=$((tot_b+before)); tot_a=$((tot_a+after)); n=$((n+1))
done < "$LIST"

[ "$DRYRUN" = "--dry-run" ] && exit 0
awk -v b="$tot_b" -v a="$tot_a" -v n="$n" -v w="$warn" -v s="$skipped" 'BEGIN{
  printf "\nProcessed %d files | skipped(bmp/gif) %d | still-over-cap %d\n", n, s, w;
  printf "Before: %.2f GB  After: %.2f GB  Saved: %.2f GB (%.0f%%)\n", b/1e9, a/1e9, (b-a)/1e9, (b?100*(b-a)/b:0)}'
echo "Backups: $BACKUP"
echo "Log:     $LOG   (grep OVER_CAP to see any that resisted the 1MB cap)"
