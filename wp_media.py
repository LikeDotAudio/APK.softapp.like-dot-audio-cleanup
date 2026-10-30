#!/usr/bin/env python3
# Part of the APK.audio project — http://APK.audio — made by Anthony Kuzub
# MIT Licence. Free, for everyone, for ever. Full text in LICENSE at the root.
"""
wp_media.py — one tool for WordPress media housekeeping.

WHICH SITE is not a property of this file. `--dest` and `--uploads` name the
install, and the three tools beside this one require APK_SITE_URL and
APK_WEBROOT with no default, for the same reason: this folder serviced two
WordPress installs and its scripts disagreed about which. PLAN-120.01 step 5.

Structure:
  1. Config     — load .env
  2. Connection — a reusable SSH connection manager (context manager)
  3. Tasks      — subcommands that use (or don't use) the connection:
                    scan   : SSH in, inventory wp-content/uploads -> envelope.csv/.json
                    plan   : read envelope.json, dry-run resize plan -> resize_plan.csv
                    resize : local copies resized into a staging dir (--dry-run previews)
                    upload : SFTP the staging dir over the server's uploads
                             (dry-run preview unless --commit)

Usage:
  python3 wp_media.py scan   [--dimensions 200] [--out envelope]
  python3 wp_media.py plan   [--max-dim 2560] [--envelope envelope.json]
  python3 wp_media.py resize --src LOCAL --dst STAGING [--max-size-mb 0.7] [--dry-run]
  python3 wp_media.py upload --src STAGING --dest SERVER_UPLOADS [--limit N] [--commit]

SSH/config comes from .env (APK_SSH_HOST, APK_SSH_USER, APK_SSH_KEY, ...).
CLI flags override .env. 'scan' and 'upload' connect; 'plan' and 'resize' are
offline. Only `upload --commit` modifies the server: it REPLACES server files.

Requires: paramiko  (pip install paramiko)
"""

import argparse
import csv
import getpass
import io
import json
import os
import re
import socket
import stat
import subprocess
import sys
import time
from collections import defaultdict

try:
    import paramiko
except ImportError:
    sys.exit("Missing dependency: paramiko\n  pip install paramiko")


# --------------------------------------------------------------------------- #
# 1. Config
# --------------------------------------------------------------------------- #
def load_environment(path=".env"):
    """Minimal .env loader (no dependency). Real env vars and CLI flags win."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), path)
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


# --------------------------------------------------------------------------- #
# 2. Connection manager
# --------------------------------------------------------------------------- #
class Connection:
    """SSH connection manager. Use as a context manager:

        with Connection.from_args(args) as conn:
            code, out, err = conn.run("uptime")
            for line in conn.stream("find ..."):
                ...
    """

    def __init__(self, host, port, user, key=None, password=None, passphrase=None):
        self.host, self.port, self.user = host, port, user
        self.key, self.password, self.passphrase = key, password, passphrase
        self.client = None
        self.sftp = None

    @classmethod
    def from_args(cls, args):
        return cls(
            host=args.host, port=args.port, user=args.user,
            key=None if args.password else args.key,
            password=os.environ.get("APK_SSH_PASSWORD") if (
                args.password or (os.environ.get("APK_SSH_PASSWORD") and not args.key)
            ) else None,
            passphrase=os.environ.get("APK_SSH_PASSPHRASE") or None,
        )

    def __enter__(self):
        if not self.host or not self.user:
            sys.exit("Missing SSH host/user. Set APK_SSH_HOST/APK_SSH_USER in .env "
                     "or pass --host/--user.")
        self.client = paramiko.SSHClient()
        self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        kwargs = dict(hostname=self.host, port=self.port, username=self.user,
                      timeout=30, allow_agent=False, look_for_keys=False)
        print(f"Connecting to {self.user}@{self.host}:{self.port} ...")
        try:
            if self.password is not None:
                kwargs["password"] = self.password or safe_getpass(
                    f"Password for {self.user}@{self.host}: ")
                self.client.connect(**kwargs)
            else:
                key = os.path.expanduser(self.key or "~/.ssh/id_rsa")
                if not os.path.exists(key):
                    sys.exit(f"\nPrivate key not found: {key}\n"
                             f"Download it from cPanel (SSH Access -> Manage SSH Keys ->\n"
                             f"View/Download the PRIVATE key) to that path, then chmod 600 it.\n"
                             f"Or set APK_SSH_KEY in .env to wherever it lives.")
                kwargs["key_filename"] = key
                if self.passphrase:
                    kwargs["passphrase"] = self.passphrase
                try:
                    self.client.connect(**kwargs)
                except paramiko.PasswordRequiredException:
                    kwargs["passphrase"] = safe_getpass(f"Passphrase for {key}: ")
                    self.client.connect(**kwargs)
        except (socket.timeout, TimeoutError):
            sys.exit(f"\nTimed out connecting to {self.host}:{self.port}.\n"
                     f"  - Is SSH enabled on the cPanel plan?\n"
                     f"  - Some hosts use a non-standard port (set APK_SSH_PORT in .env).\n"
                     f"  - Check a firewall isn't blocking outbound SSH.")
        except paramiko.AuthenticationException:
            sys.exit(f"\nAuthentication failed for {self.user}@{self.host}.\n"
                     f"  - Is the PUBLIC key authorized in cPanel (SSH Access -> Manage\n"
                     f"    SSH Keys -> Authorize)?\n"
                     f"  - Is APK_SSH_USER the right cPanel username?\n"
                     f"  - Wrong passphrase? Check APK_SSH_PASSPHRASE.")
        except (socket.gaierror, OSError) as e:
            sys.exit(f"\nCould not reach {self.host}:{self.port}: {e}")
        # Open SFTP — works even on jailed accounts where shell/exec is disabled.
        try:
            self.sftp = self.client.open_sftp()
        except Exception as e:
            sys.exit(f"\nConnected, but couldn't open SFTP: {e}")
        return self

    def __exit__(self, *_exc):
        if self.sftp:
            self.sftp.close()
        if self.client:
            self.client.close()

    def run(self, command):
        """Run a command, return (exit_code, stdout, stderr) as strings."""
        _, stdout, stderr = self.client.exec_command(command)
        out = stdout.read().decode("utf-8", "replace")
        err = stderr.read().decode("utf-8", "replace")
        return stdout.channel.recv_exit_status(), out, err

    def stream(self, command):
        """Run a command, yielding stdout lines as they arrive.
        After iteration, .last_exit and .last_error hold the result/stderr."""
        _, stdout, stderr = self.client.exec_command(command)
        for raw in stdout:
            yield raw.rstrip("\n")
        self.last_exit = stdout.channel.recv_exit_status()
        self.last_error = stderr.read().decode("utf-8", "replace")


def safe_getpass(prompt):
    """getpass that fails cleanly when there's no interactive terminal."""
    try:
        return getpass.getpass(prompt)
    except (EOFError, OSError):
        sys.exit("\nNo interactive terminal to read a secret. Either run this in a "
                 "real terminal,\nor put the value in .env "
                 "(APK_SSH_PASSPHRASE / APK_SSH_PASSWORD).")


def shq(s):
    """Minimal single-quote shell escaping."""
    return "'" + s.replace("'", "'\\''") + "'"


def sftp_mkdirs(sftp, remote_directory):
    """mkdir -p over SFTP (paths relative to the SSH home dir)."""
    cur = ""
    for part in remote_directory.strip("/").split("/"):
        cur = part if not cur else f"{cur}/{part}"
        try:
            sftp.stat(cur)
        except IOError:
            try:
                sftp.mkdir(cur)
            except IOError:
                pass  # race or already exists


def sftp_walk(sftp, root):
    """Recursively yield (path, size_bytes, mtime_epoch) for every file under
    root, over SFTP only (no shell needed — works on jailed cPanel accounts)."""
    stack = [root]
    while stack:
        d = stack.pop()
        try:
            entries = sftp.listdir_attr(d)
        except IOError:
            continue  # unreadable dir — skip
        for a in entries:
            path = f"{d}/{a.filename}"
            if stat.S_ISDIR(a.st_mode):
                stack.append(path)
            elif stat.S_ISREG(a.st_mode):
                yield path, a.st_size, a.st_mtime


# --- image dimensions parsed straight from file headers (no ImageMagick) --- #
def _jpeg_size(d):
    i, n = 2, len(d)
    while i + 9 < n:
        if d[i] != 0xFF:
            i += 1
            continue
        m = d[i + 1]
        if m == 0xD8 or m == 0xD9 or 0xD0 <= m <= 0xD7:
            i += 2
            continue
        if i + 4 > n:
            break
        seg = (d[i + 2] << 8) | d[i + 3]
        if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
            if i + 9 <= n:
                return ((d[i + 7] << 8) | d[i + 8], (d[i + 5] << 8) | d[i + 6])
            break
        i += 2 + seg
    return None


def _png_size(d):
    if d[:8] == b"\x89PNG\r\n\x1a\n" and d[12:16] == b"IHDR":
        return int.from_bytes(d[16:20], "big"), int.from_bytes(d[20:24], "big")
    return None


def _gif_size(d):
    if d[:6] in (b"GIF87a", b"GIF89a"):
        return int.from_bytes(d[6:8], "little"), int.from_bytes(d[8:10], "little")
    return None


def _webp_size(d):
    if d[:4] != b"RIFF" or d[8:12] != b"WEBP":
        return None
    format = d[12:16]
    if format == b"VP8 ":
        return (int.from_bytes(d[26:28], "little") & 0x3FFF,
                int.from_bytes(d[28:30], "little") & 0x3FFF)
    if format == b"VP8L":
        bits = int.from_bytes(d[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if format == b"VP8X":
        return (1 + int.from_bytes(d[24:27], "little"),
                1 + int.from_bytes(d[27:30], "little"))
    return None


def read_dimensions(sftp, path, nbytes=131072):
    """Read the first chunk of a remote image and parse its pixel dimensions."""
    try:
        with sftp.open(path, "rb") as f:
            f.prefetch()
            d = f.read(nbytes)
    except Exception:
        return None, None
    for parser in (_jpeg_size, _png_size, _gif_size, _webp_size):
        r = parser(d)
        if r:
            return r
    return None, None


# --------------------------------------------------------------------------- #
# Shared helpers
# --------------------------------------------------------------------------- #
THUMB_RE = re.compile(r"-(\d+)x(\d+)(?:-c)?\.[A-Za-z0-9]+$")   # foo-300x200.jpg
SCALED_RE = re.compile(r"-scaled\.[A-Za-z0-9]+$", re.I)         # foo-scaled.jpg
EDITED_RE = re.compile(r"-e\d{10,}", re.I)                      # foo-e1712345678.jpg
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".avif", ".bmp", ".tiff"}


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{n} B"
        n /= 1024


def emit_status(line):
    sys.stdout.write("\r\033[K" + line[:120])
    sys.stdout.flush()


def emit_note(line):
    sys.stdout.write("\r\033[K" + line + "\n")
    sys.stdout.flush()


def classify(path):
    """Return (category, base_attachment, width_or_None, height_or_None)."""
    name = os.path.basename(path)
    extension = os.path.splitext(name)[1].lower()
    is_image = extension in IMAGE_EXTS
    m = THUMB_RE.search(name)
    if is_image and m:
        base = name[:m.start()] + extension
        return "thumbnail", strip_suffixes(base), int(m.group(1)), int(m.group(2))
    if is_image and SCALED_RE.search(name):
        return "scaled", strip_suffixes(SCALED_RE.sub(extension, name)), None, None
    if is_image:
        return "original", strip_suffixes(name), None, None
    return "other", name, None, None


def strip_suffixes(name):
    extension = os.path.splitext(name)[1].lower()
    stem = name[: -len(extension)] if extension else name
    stem = EDITED_RE.sub("", stem)
    stem = re.sub(r"-scaled$", "", stem, flags=re.I)
    stem = re.sub(r"-(\d+)x(\d+)(?:-c)?$", "", stem)
    return stem + extension


CSV_FIELDS = ["folder", "filename", "size_bytes", "size_human", "mtime",
              "category", "attachment", "width", "height", "path"]


def csv_row(r):
    return {
        "folder": os.path.dirname(r["path"]),
        "filename": os.path.basename(r["path"]),
        "size_bytes": r["size"],
        "size_human": human(r["size"]),
        "mtime": r["mtime"],
        "category": r["category"],
        "attachment": r["attachment"],
        "width": r["width"],
        "height": r["height"],
        "path": r["path"],
    }


# --------------------------------------------------------------------------- #
# 3a. Task: scan
# --------------------------------------------------------------------------- #
def gather(connection, uploads, out, big_bytes):
    """Walk the uploads tree over SFTP: write each row to CSV live, show progress."""
    records, total = [], 0
    f = open(f"{out}.csv", "w", newline="")
    writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
    writer.writeheader()
    f.flush()

    for path, size, mtime_epoch in sftp_walk(connection.sftp, uploads.rstrip("/")):
        mtime = time.strftime("%Y-%m-%d", time.localtime(mtime_epoch))
        cat, base, w, h = classify(path)
        r = {"path": path, "size": size, "mtime": mtime,
             "category": cat, "attachment": base, "width": w, "height": h}
        records.append(r)
        total += size
        writer.writerow(csv_row(r))
        f.flush()
        if size >= big_bytes:
            emit_note(f"  found  {human(size):>9}  {path}")
        if len(records) % 20 == 0 or size >= big_bytes:
            emit_status(f"[{len(records):,} files | {human(total)}]  {os.path.dirname(path)}")

    f.close()
    emit_status(f"[{len(records):,} files | {human(total)}]  scan complete")
    sys.stdout.write("\n")
    return records


def add_dimensions(connection, records, top_n):
    """Read real pixel dims for the N largest originals from their file headers
    over SFTP (no shell / ImageMagick needed)."""
    originals = sorted((r for r in records if r["category"] in ("original", "scaled")),
                       key=lambda r: r["size"], reverse=True)[:top_n]
    for i, r in enumerate(originals, 1):
        w, h = read_dimensions(connection.sftp, r["path"])
        if w and h:
            r["width"], r["height"] = w, h
        if i % 10 == 0 or i == len(originals):
            emit_status(f"  dimensions {i}/{len(originals)} ...")
    sys.stdout.write("\n")


def rewrite_csv(records, out):
    with open(f"{out}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        w.writeheader()
        for r in sorted(records, key=lambda r: r["path"]):
            w.writerow(csv_row(r))


def summarize(records, big_bytes):
    total = sum(r["size"] for r in records)
    by_cat = defaultdict(lambda: [0, 0])
    footprint = defaultdict(int)
    for r in records:
        by_cat[r["category"]][0] += 1
        by_cat[r["category"]][1] += r["size"]
        footprint[r["attachment"]] += r["size"]
    originals = [r for r in records if r["category"] in ("original", "scaled")]
    candidates = [r for r in originals if r["size"] > big_bytes]
    return {
        "total_files": len(records),
        "total_bytes": total,
        "by_category": {k: {"count": v[0], "bytes": v[1]} for k, v in by_cat.items()},
        "resize_candidates": len(candidates),
        "reclaimable_bytes_estimate": sum(r["size"] for r in candidates),
        "top_files": sorted(records, key=lambda r: r["size"], reverse=True)[:20],
        "top_attachments": [{"attachment": a, "bytes": b} for a, b in
                            sorted(footprint.items(), key=lambda kv: kv[1], reverse=True)[:20]],
    }


def print_scan_summary(s):
    print("\n=== WordPress media envelope ===")
    print(f"Total files : {s['total_files']:,}")
    print(f"Total size  : {human(s['total_bytes'])}")
    print("\nBy category:")
    for cat, v in sorted(s["by_category"].items(), key=lambda kv: -kv[1]["bytes"]):
        print(f"  {cat:10} {v['count']:>7,} files   {human(v['bytes']):>10}")
    print(f"\nResize candidates (originals > threshold): {s['resize_candidates']:,}")
    print(f"Rough reclaimable if resized/offloaded  : {human(s['reclaimable_bytes_estimate'])}")
    print("\nTop 10 largest files:")
    for r in s["top_files"][:10]:
        dim = f"{r['width']}x{r['height']}" if r["width"] else "?"
        print(f"  {human(r['size']):>9}  {dim:>10}  {r['path']}")


def task_scan(args):
    big_bytes = int(args.big_mb * 1024 * 1024)
    with Connection.from_args(args) as connection:
        print(f"Scanning {args.uploads} (writing {args.out}.csv live) ...\n")
        records = gather(connection, args.uploads, args.out, big_bytes)
        if not records:
            print("No files found — check --uploads / APK_UPLOADS.")
            return
        if args.dimensions:
            print(f"Fetching real dimensions for {args.dimensions} largest originals ...")
            add_dimensions(connection, records, args.dimensions)
            rewrite_csv(records, args.out)
    summary = summarize(records, big_bytes)
    with open(f"{args.out}.json", "w") as f:
        json.dump({"summary": summary, "files": records}, f, indent=2)
    print_scan_summary(summary)
    print(f"\nWrote {args.out}.csv and {args.out}.json")


# --------------------------------------------------------------------------- #
# 3b. Task: plan  (offline — no connection)
# --------------------------------------------------------------------------- #
def plan_file(r, max_dim, unknown_ratio):
    size, width, height = r["size"], r.get("width"), r.get("height")
    if width and height:
        longest = max(width, height)
        if longest <= max_dim:
            return None
        scale = max_dim / longest
        new_size = int(size * scale * scale)
        return {"path": r["path"], "current_bytes": size, "current_dims": f"{width}x{height}",
                "target_dims": f"{round(width*scale)}x{round(height*scale)}",
                "est_new_bytes": new_size, "est_saved_bytes": size - new_size,
                "confidence": "measured"}
    new_size = int(size * unknown_ratio)
    return {"path": r["path"], "current_bytes": size, "current_dims": "unknown",
            "target_dims": f"<= {max_dim}px (est)", "est_new_bytes": new_size,
            "est_saved_bytes": size - new_size, "confidence": "estimated"}


def task_plan(args):
    if not os.path.exists(args.envelope):
        sys.exit(f"Envelope not found: {args.envelope}\n"
                 f"Run the scan first:  python3 {os.path.basename(__file__)} scan")
    with open(args.envelope) as f:
        files = json.load(f).get("files", [])
    min_bytes = int(args.min_mb * 1024 * 1024)

    plans = []
    for r in files:
        if r.get("category") in ("original", "scaled") and r["size"] >= min_bytes:
            p = plan_file(r, args.max_dim, args.unknown_ratio)
            if p:
                plans.append(p)
    plans.sort(key=lambda p: p["est_saved_bytes"], reverse=True)

    with open(f"{args.out}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["path", "current_dims", "current_bytes",
                                          "target_dims", "est_new_bytes",
                                          "est_saved_bytes", "confidence"])
        w.writeheader()
        w.writerows(plans)

    measured = sum(1 for p in plans if p["confidence"] == "measured")
    estimated = len(plans) - measured
    total_now = sum(p["current_bytes"] for p in plans)
    total_after = sum(p["est_new_bytes"] for p in plans)
    saved = total_now - total_after
    print("\n=== Resize plan (DRY RUN — nothing changed) ===")
    print(f"Target longest edge : {args.max_dim}px")
    print(f"Files to resize     : {len(plans):,}  ({measured:,} measured, {estimated:,} estimated)")
    print(f"Current size of set : {human(total_now)}")
    print(f"Estimated after     : {human(total_after)}")
    print(f"Estimated SAVINGS   : {human(saved)}  "
          f"({(saved/total_now*100) if total_now else 0:.0f}%)")
    if estimated:
        print(f"\n  Note: {estimated:,} files have no known dimensions "
              f"(flat {args.unknown_ratio:.0%} estimate). Re-run 'scan --dimensions' for precision.")
    print("\nTop 10 savings:")
    for p in plans[:10]:
        print(f"  save {human(p['est_saved_bytes']):>9}  "
              f"{p['current_dims']:>11} -> {p['target_dims']:<14} "
              f"[{p['confidence']:9}]  {p['path']}")
    print(f"\nWrote {args.out}.csv")


# --------------------------------------------------------------------------- #
# 3c. Task: resize  (fully local — reads a backup, writes resized copies)
# --------------------------------------------------------------------------- #
RESIZE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}


def _pngquant(data):
    """Lossy-compress a PNG via pngquant; return smaller bytes or None."""
    try:
        p = subprocess.run(["pngquant", "--quality=65-90", "--strip", "--force", "-"],
                           input=data, capture_output=True, timeout=180)
        if p.returncode == 0 and p.stdout:
            return p.stdout
    except Exception:
        pass
    return None


def resize_bytes(data, extension, max_dim, jpeg_quality):
    """Resize image bytes so the longest edge <= max_dim.
    Returns (new_bytes, (orig_w, orig_h)) or (None, dims) if skipped."""
    from PIL import Image, ImageOps
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        return None, None  # not a decodable image
    im = ImageOps.exif_transpose(im)  # bake orientation so nothing ends up rotated
    width, height = im.size
    if max(width, height) <= max_dim:
        return None, (width, height)  # already within target
    scale = max_dim / max(width, height)
    im = im.resize((round(width * scale), round(height * scale)), Image.LANCZOS)
    out = io.BytesIO()
    e = extension.lower().lstrip(".")
    if e in ("jpg", "jpeg"):
        im.convert("RGB").save(out, "JPEG", quality=jpeg_quality,
                               optimize=True, progressive=True)
        nd = out.getvalue()
    elif e == "png":
        im.save(out, "PNG", optimize=True)
        nd = out.getvalue()
        q = _pngquant(nd)
        if q and len(q) < len(nd):
            nd = q
    elif e == "webp":
        im.save(out, "WEBP", quality=jpeg_quality, method=6)
        nd = out.getvalue()
    else:
        return None, (width, height)
    return nd, (width, height)


def resize_to_cap(data, extension, max_dim, q_start, cap_bytes):
    """Resize to <= max_dim, then reduce quality (and, if needed, dimensions)
    until the encoded file is <= cap_bytes. Returns (new_bytes, (orig_w, orig_h))
    or (None, None) if undecodable. new_bytes is the smallest achieved even if the
    cap could not quite be met."""
    from PIL import Image, ImageOps
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        return None, None
    im = ImageOps.exif_transpose(im)
    width, height = im.size
    e = extension.lower().lstrip(".")
    longest = max(width, height)

    def encode(image, q):
        out = io.BytesIO()
        if e in ("jpg", "jpeg"):
            image.convert("RGB").save(out, "JPEG", quality=q, optimize=True,
                                      progressive=True)
            return out.getvalue()
        if e == "png":
            image.save(out, "PNG", optimize=True)
            d = out.getvalue()
            q2 = _pngquant(d)
            return q2 if (q2 and len(q2) < len(d)) else d
        if e == "webp":
            image.save(out, "WEBP", quality=q, method=6)
            return out.getvalue()
        return None

    best = None
    dim = min(longest, max_dim)
    while dim >= 640:
        work = im if dim == longest else im.resize(
            (max(1, round(width * dim / longest)), max(1, round(height * dim / longest))),
            Image.LANCZOS)
        qualities = range(q_start, 33, -6) if e in ("jpg", "jpeg", "webp") else [q_start]
        for q in qualities:
            nd = encode(work, q)
            if not nd:
                continue
            if best is None or len(nd) < len(best):
                best = nd
            if len(nd) <= cap_bytes:
                return nd, (width, height)
        dim = int(dim * 0.85)  # quality alone didn't fit — shrink and retry
    return best, (width, height)


def task_resize(args):
    source = os.path.abspath(os.path.expanduser(args.src or ""))
    destination = os.path.abspath(os.path.expanduser(args.dst or ""))
    if not os.path.isdir(source):
        sys.exit(f"--src is not a directory: {source}")
    if not destination:
        sys.exit("--dst is required (the Re-Upload staging folder).")
    from PIL import Image
    min_bytes = int(args.min_mb * 1024 * 1024)
    cap_bytes = int(args.max_size_mb * 1024 * 1024) if args.max_size_mb > 0 else 0
    mode = "DRY RUN (writing nothing)" if args.dry_run else f"writing to {destination}"
    gate = (f"cap<= {args.max_size_mb}MB" if cap_bytes else f"min> {args.min_mb}MB")
    print(f"Resizing originals in {source}\n  -> {mode}\n"
          f"  max-dim={args.max_dim}px  jpeg-q={args.jpeg_quality}  {gate}\n")

    seen = cand = written = skipped_small = 0
    cur_bytes = new_bytes = 0
    for root, _dirs, files in os.walk(source):
        for name in sorted(files):
            extension = os.path.splitext(name)[1].lower()
            if extension not in RESIZE_EXTS or THUMB_RE.search(name):
                continue  # skip non-images and WP-generated thumbnails
            path = os.path.join(root, name)
            try:
                size = os.path.getsize(path)
            except OSError:
                continue
            seen += 1
            if cap_bytes:
                # Candidate if over the size cap, OR still oversized in dimensions.
                if size <= cap_bytes:
                    try:
                        with Image.open(path) as im:
                            lw, lh = im.size
                    except Exception:
                        continue
                    if max(lw, lh) <= args.max_dim:
                        skipped_small += 1
                        continue
            elif size < min_bytes:
                skipped_small += 1
                continue
            with open(path, "rb") as fh:
                data = fh.read()
            if cap_bytes:
                nd, dims = resize_to_cap(data, extension, args.max_dim,
                                         args.jpeg_quality, cap_bytes)
            else:
                nd, dims = resize_bytes(data, extension, args.max_dim, args.jpeg_quality)
            if nd is None or len(nd) >= size:
                continue  # already small enough, or resize didn't help
            cand += 1
            cur_bytes += size
            new_bytes += len(nd)
            rel = os.path.relpath(path, source)
            if not args.dry_run:
                operation = os.path.join(destination, rel)
                os.makedirs(os.path.dirname(operation), exist_ok=True)
                with open(operation, "wb") as of:
                    of.write(nd)
                written += 1
            if cand % 10 == 0:
                emit_status(f"[{cand} resized | saved {human(cur_bytes - new_bytes)}]  {rel}")
            if args.limit and cand >= args.limit:
                break
        else:
            continue
        break  # inner loop hit the limit

    sys.stdout.write("\n")
    skip_reason = (f"already <= {args.max_size_mb}MB & <= {args.max_dim}px"
                   if cap_bytes else f"under {args.min_mb}MB")
    print("\n=== Resize summary ===")
    print(f"Images scanned      : {seen:,}  (skipped {skipped_small:,} {skip_reason})")
    print(f"Resized             : {cand:,}" + ("" if args.dry_run else f"  (written: {written:,})"))
    print(f"Original size (set) : {human(cur_bytes)}")
    print(f"New size (set)      : {human(new_bytes)}")
    print(f"SPACE SAVED         : {human(cur_bytes - new_bytes)}  "
          f"({((cur_bytes-new_bytes)/cur_bytes*100) if cur_bytes else 0:.0f}%)")
    if args.dry_run:
        print("\n(dry run — no files written. Re-run without --dry-run to stage them.)")
    else:
        print(f"\nStaged {written:,} resized copies under: {destination}")
        print("Originals were NOT modified. Review, then upload Re-Upload/* to the "
              "server's\nwp-content/uploads/ (same relative paths) when ready.")


# --------------------------------------------------------------------------- #
# 3d. Task: upload  (SFTP the staged copies onto the server)
# --------------------------------------------------------------------------- #
def task_upload(args):
    source = os.path.abspath(os.path.expanduser(args.src or ""))
    destination = (args.dest or "").rstrip("/")
    if not os.path.isdir(source):
        sys.exit(f"--src is not a directory: {source}")
    if not destination:
        sys.exit("--dest is required (server uploads dir, e.g. "
                 "public_html/<your-site>/wp-content/uploads). There is no\n  default: this toolkit reaches more than one install.")

    files = []
    for root, _dirs, names in os.walk(source):
        for n in sorted(names):
            lp = os.path.join(root, n)
            files.append((lp, os.path.relpath(lp, source), os.path.getsize(lp)))
    files.sort()
    if args.limit:
        files = files[:args.limit]

    commit = args.commit
    print(f"{'UPLOADING' if commit else 'DRY RUN — no changes'}: "
          f"{len(files):,} files\n  from {source}\n  to   {destination}/\n")

    up = skipped = mismatched = 0
    sent_bytes = 0
    made = set()
    with Connection.from_args(args) as connection:
        sftp = connection.sftp
        for i, (lp, rel, size) in enumerate(files, 1):
            remote = f"{destination}/{rel.replace(os.sep, '/')}"

            if not commit:
                if i <= 15:  # only stat the few we preview — keeps dry-run fast
                    try:
                        rsize = sftp.stat(remote).st_size
                        tag = ("unchanged" if rsize == size else
                               f"replace {human(rsize)} -> {human(size)}")
                    except IOError:
                        tag = "NEW (no server file)"
                    print(f"  {tag:28}  {rel}")
                continue

            rdir = remote.rsplit("/", 1)[0]
            if rdir not in made:
                sftp_mkdirs(sftp, rdir)
                made.add(rdir)
            try:
                sftp.put(lp, remote)
                if sftp.stat(remote).st_size == size:
                    up += 1
                    sent_bytes += size
                else:
                    mismatched += 1
                    emit_note(f"  SIZE MISMATCH after upload: {rel}")
            except Exception as e:
                mismatched += 1
                emit_note(f"  FAILED {rel}: {e}")
            if i % 10 == 0 or i == len(files):
                emit_status(f"[{up}/{len(files)} uploaded | {human(sent_bytes)}]  {rel}")

    sys.stdout.write("\n")
    print("\n=== Upload summary ===")
    if not commit:
        total = human(sum(s for _, _, s in files))
        if len(files) > 15:
            print(f"  ... ({len(files) - 15:,} more not shown)")
        print(f"\nWould upload {len(files):,} files ({total}).")
        print("Re-run with --commit to send. (Add --limit N first for a test batch.)")
    else:
        print(f"Uploaded : {up:,} files ({human(sent_bytes)})")
        if mismatched:
            print(f"PROBLEMS : {mismatched:,} files failed or size-mismatched (see above)")
        print(f"Skipped  : {skipped:,}")
        print("\nServer originals were replaced with the resized copies. Your local "
              "backup\nremains the archive of the full-res originals.")


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def add_ssh_args(p):
    p.add_argument("--host", default=os.environ.get("APK_SSH_HOST"),
                   help="SSH host [env APK_SSH_HOST]")
    p.add_argument("--port", type=int, default=int(os.environ.get("APK_SSH_PORT", 22)),
                   help="SSH port [env APK_SSH_PORT]")
    p.add_argument("--user", default=os.environ.get("APK_SSH_USER"),
                   help="SSH username [env APK_SSH_USER]")
    p.add_argument("--key", default=os.environ.get("APK_SSH_KEY"),
                   help="Private key path [env APK_SSH_KEY]")
    p.add_argument("--password", action="store_true",
                   help="Use password auth (reads APK_SSH_PASSWORD, else prompts)")


def build_parser():
    parser = argparse.ArgumentParser(
        description="WordPress media housekeeping (scan + plan). The site is named by --uploads / --dest, never defaulted.")
    sub = parser.add_subparsers(dest="cmd")

    s = sub.add_parser("scan", help="SSH in and inventory the media library")
    add_ssh_args(s)
    s.add_argument("--uploads",
                   default=os.environ.get("APK_UPLOADS", "public_html/wp-content/uploads"),
                   help="Uploads dir [env APK_UPLOADS]")
    s.add_argument("--out", default="envelope", help="Output basename (default: envelope)")
    s.add_argument("--dimensions", type=int, default=0, metavar="N",
                   help="Fetch real pixel dims for the N largest originals (0 = skip)")
    s.add_argument("--big-mb", type=float, default=1.0,
                   help="Flag originals over this many MB (default: 1.0)")
    s.set_defaults(func=task_scan)

    p = sub.add_parser("plan", help="Dry-run resize plan from an envelope (offline)")
    p.add_argument("--envelope", default="envelope.json", help="Input manifest")
    p.add_argument("--max-dim", type=int, default=2560, help="Target longest edge (px)")
    p.add_argument("--min-mb", type=float, default=0.5, help="Ignore originals under this")
    p.add_argument("--unknown-ratio", type=float, default=0.5,
                   help="Assumed post/pre size ratio when dims unknown")
    p.add_argument("--out", default="resize_plan", help="Output basename")
    p.set_defaults(func=task_plan)

    r = sub.add_parser("resize", help="Resize oversized originals into a local "
                                      "staging folder (no server changes)")
    r.add_argument("--src", default=os.environ.get("APK_LOCAL_UPLOADS"),
                   help="Local uploads dir to read from [env APK_LOCAL_UPLOADS]")
    r.add_argument("--dst", default=os.environ.get("APK_REUPLOAD_DIR"),
                   help="Local staging dir for resized copies [env APK_REUPLOAD_DIR]")
    r.add_argument("--max-dim", type=int, default=2560, help="Target longest edge (px)")
    r.add_argument("--jpeg-quality", type=int, default=82, help="JPEG quality (default 82)")
    r.add_argument("--min-mb", type=float, default=0.5,
                   help="Ignore images under this many MB (default 0.5; "
                        "ignored when --max-size-mb is set)")
    r.add_argument("--max-size-mb", type=float, default=0, metavar="MB",
                   help="Cap each OUTPUT file at this many MB: step quality/dimensions "
                        "down until it fits (e.g. 0.7). Overrides the --min-mb gate.")
    r.add_argument("--limit", type=int, default=0, metavar="N",
                   help="Stop after N resized (0 = all; use a small N for a test batch)")
    r.add_argument("--dry-run", action="store_true", help="Preview only; write nothing")
    r.set_defaults(func=task_resize)

    u = sub.add_parser("upload", help="SFTP staged resized copies onto the server "
                                      "(dry-run unless --commit)")
    add_ssh_args(u)
    u.add_argument("--src", default=os.environ.get("APK_REUPLOAD_DIR"),
                   help="Local staging dir to upload [env APK_REUPLOAD_DIR]")
    u.add_argument("--dest", default=os.environ.get("APK_SERVER_UPLOADS"),
                   help="Server uploads dir to write into [env APK_SERVER_UPLOADS]")
    u.add_argument("--commit", action="store_true",
                   help="Actually upload (default is a dry-run preview)")
    u.add_argument("--limit", type=int, default=0, metavar="N",
                   help="Only send the first N files (use for a test batch)")
    u.set_defaults(func=task_upload)
    return parser


def main():
    load_environment()
    parser = build_parser()
    args = parser.parse_args()
    if not getattr(args, "cmd", None):
        # No subcommand (e.g. hit "Run" in the IDE with no args): show help, don't crash.
        parser.print_help()
        print("\nExamples:\n"
              "  python3 wp_media.py scan --dimensions 200\n"
              "  python3 wp_media.py plan")
        return
    args.func(args)


if __name__ == "__main__":
    main()
