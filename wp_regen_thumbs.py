#!/usr/bin/env python3
# Part of the APK.audio project — http://APK.audio — made by Anthony Kuzub
# MIT Licence. Free, for everyone, for ever. Full text in LICENSE at the root.
"""
wp_regen_thumbs.py — rebuild WordPress thumbnails on a jailed cPanel host.

This account has SSH shell access DISABLED, so `wp media regenerate` (WP-CLI)
cannot run over SSH. Instead this script:

  1. SFTP-uploads a tiny, token-protected PHP endpoint into the site webroot.
  2. Triggers it over HTTPS in time-boxed batches. The endpoint calls
     WordPress's own wp_generate_attachment_metadata() / wp_update_attachment_metadata(),
     which recreates every registered thumbnail size and refreshes the DB metadata.
  3. Deletes the PHP endpoint when finished (always, even on error).

Config comes from .env (APK_SSH_*, APK_SITE_URL, APK_WEBROOT). CLI flags override.

Usage:
  python3 wp_regen_thumbs.py count                 # how many image attachments (safe)
  python3 wp_regen_thumbs.py regen --limit 20      # test batch
  python3 wp_regen_thumbs.py regen --all           # everything

Requires: paramiko
"""

import argparse
import json
import os
import secrets
import ssl
import sys
import time
import urllib.request
import urllib.error
import urllib.parse

try:
    import paramiko
except ImportError:
    sys.exit("Missing dependency: paramiko\n  pip install paramiko")


# --- the PHP endpoint uploaded to the server (token is substituted in) ------ #
PHP_ENDPOINT = r"""<?php
/* Temporary thumbnail-regeneration endpoint. Safe to delete. */
$TOKEN = '__TOKEN__';
if (!isset($_GET['token']) || !hash_equals($TOKEN, (string)$_GET['token'])) {
    http_response_code(403);
    header('Content-Type: application/json');
    echo json_encode(array('error' => 'forbidden'));
    exit;
}
define('WP_USE_THEMES', false);
require __DIR__ . '/wp-load.php';
require_once ABSPATH . 'wp-admin/includes/image.php';
require_once ABSPATH . 'wp-admin/includes/media.php';
header('Content-Type: application/json');
@set_time_limit(0);
@ini_set('memory_limit', '512M');

$action = isset($_GET['action']) ? $_GET['action'] : 'count';

if ($action === 'count') {
    $ids = get_posts(array('post_type' => 'attachment', 'post_mime_type' => 'image',
        'post_status' => 'inherit', 'fields' => 'ids', 'numberposts' => -1));
    echo json_encode(array('total' => count($ids)));
    exit;
}

$offset = isset($_GET['offset']) ? intval($_GET['offset']) : 0;
$budget = isset($_GET['seconds']) ? floatval($_GET['seconds']) : 20.0;
$batch  = isset($_GET['batch']) ? intval($_GET['batch']) : 500;
$start  = microtime(true);

$ids = get_posts(array('post_type' => 'attachment', 'post_mime_type' => 'image',
    'post_status' => 'inherit', 'fields' => 'ids', 'numberposts' => $batch,
    'offset' => $offset, 'orderby' => 'ID', 'order' => 'ASC'));

$done = 0; $errors = array(); $i = 0; $items = array();
foreach ($ids as $id) {
    $file = get_attached_file($id);
    if ($file && file_exists($file)) {
        $meta = wp_generate_attachment_metadata($id, $file);
        if (!is_wp_error($meta) && !empty($meta)) {
            wp_update_attachment_metadata($id, $meta);
            $done++;
            $sizes = isset($meta['sizes']) ? array_keys($meta['sizes']) : array();
            $items[] = array('id' => $id, 'file' => basename($file),
                'w' => isset($meta['width']) ? $meta['width'] : 0,
                'h' => isset($meta['height']) ? $meta['height'] : 0,
                'n' => count($sizes), 'sizes' => $sizes);
        } else {
            $errors[] = $id;
            $items[] = array('id' => $id, 'file' => basename($file), 'error' => 'metadata failed');
        }
    } else {
        $errors[] = $id;
        $items[] = array('id' => $id, 'file' => $file ? basename($file) : '(missing)',
            'error' => 'file not found');
    }
    $i++;
    if ((microtime(true) - $start) > $budget) break;
}
$has_more = (count($ids) > 0) && (($i < count($ids)) || (count($ids) === $batch));
echo json_encode(array('processed' => $i, 'done' => $done, 'errors' => $errors,
    'items' => $items, 'next_offset' => $offset + $i, 'has_more' => $has_more));
"""


def load_environment(path=".env"):
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), path)
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


def connect(args):
    c = paramiko.SSHClient()
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    key = os.path.expanduser(args.key or "~/.ssh/id_rsa")
    if not os.path.exists(key):
        sys.exit(f"Private key not found: {key}")
    print(f"Connecting to {args.user}@{args.host}:{args.port} ...")
    try:
        c.connect(args.host, args.port, args.user, key_filename=key,
                  passphrase=os.environ.get("APK_SSH_PASSPHRASE") or None,
                  timeout=30, allow_agent=False, look_for_keys=False)
    except paramiko.PasswordRequiredException:
        import getpass
        c.connect(args.host, args.port, args.user, key_filename=key,
                  passphrase=getpass.getpass(f"Passphrase for {key}: "),
                  timeout=30, allow_agent=False, look_for_keys=False)
    return c


class EndpointError(Exception):
    pass


def http_json(url, context=None, timeout=120):
    try:
        with urllib.request.urlopen(url, context=context, timeout=timeout) as r:
            body = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")
        raise EndpointError(f"HTTP {e.code} from endpoint:\n{body[:500]}")
    except urllib.error.URLError as e:
        if isinstance(e.reason, ssl.SSLCertVerificationError):
            raise EndpointError(
                f"TLS certificate for this site is invalid ({e.reason}).\n"
                "Re-run with --insecure to proceed over encrypted-but-unverified HTTPS.")
        raise EndpointError(f"Could not reach endpoint: {e}")
    except Exception as e:
        raise EndpointError(f"Request failed: {e}")
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        raise EndpointError(f"Endpoint did not return JSON (WordPress error?):\n{body[:800]}")


def http_json_retry(url, context=None, timeout=120, tries=4):
    """http_json with retries/backoff, for long unattended runs."""
    for attempt in range(1, tries + 1):
        try:
            return http_json(url, context, timeout)
        except EndpointError as e:
            if attempt == tries:
                raise
            time.sleep(5 * attempt)



def require_site(args, tool):
    """APK_SITE_URL and APK_WEBROOT have no default, and this is why.

    Three scripts here defaulted to `https://phasebook.org` and
    `public_html/phasebook.org` while `wp_media.py`'s header and
    `Keys/.env.example` said APKaudio.com -- so the toolkit named two different
    WordPress installs and nothing said which one a run would reach. These tools
    DELETE and REGENERATE thumbnails; a default that silently points at the wrong
    site is worse than one that refuses to start. PLAN-120.01 step 5.
    """
    missing = [name for name, value in
               (("APK_SITE_URL", args.site_url), ("APK_WEBROOT", args.webroot))
               if not value]
    if missing:
        raise SystemExit(
            f"{tool}: {' and '.join(missing)} not set.\n"
            f"  These tools write to a live WordPress install and there is no safe\n"
            f"  default for WHICH one. Set them in .env beside this script --\n"
            f"  Keys/.env.example is the template -- or pass --site-url and\n"
            f"  --webroot on the command line.")

def main():
    load_environment()
    ap = argparse.ArgumentParser(description="Rebuild WordPress thumbnails over SSH+HTTPS.")
    ap.add_argument("action", choices=["count", "regen"], help="count (safe) or regen")
    ap.add_argument("--limit", type=int, default=0, help="regen only the first N attachments")
    ap.add_argument("--all", action="store_true", help="regen ALL attachments")
    ap.add_argument("--host", default=os.environ.get("APK_SSH_HOST"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("APK_SSH_PORT", 22)))
    ap.add_argument("--user", default=os.environ.get("APK_SSH_USER"))
    ap.add_argument("--key", default=os.environ.get("APK_SSH_KEY"))
    ap.add_argument("--site-url", default=os.environ.get("APK_SITE_URL"))
    ap.add_argument("--webroot", default=os.environ.get("APK_WEBROOT"))
    ap.add_argument("--batch-seconds", type=float, default=20.0,
                    help="server-side time budget per HTTP request")
    ap.add_argument("--insecure", action="store_true",
                    help="skip TLS cert verification (needed if the site's cert "
                         "doesn't match its hostname)")
    ap.add_argument("--start-offset", type=int, default=0,
                    help="resume regen from this attachment offset")
    ap.add_argument("--verbose", "-v", action="store_true",
                    help="print each attachment and the sizes generated, step by step")
    args = ap.parse_args()
    require_site(args, "wp_regen_thumbs.py")
    context = ssl._create_unverified_context() if args.insecure else None
    if not (args.host and args.user):
        sys.exit("Missing SSH host/user (set APK_SSH_* in .env).")
    if args.action == "regen" and not args.all and args.limit <= 0:
        sys.exit("Refusing to regen everything implicitly. Pass --limit N or --all.")

    token = secrets.token_urlsafe(24)
    fname = f"regen_{secrets.token_hex(8)}.php"
    remote = f"{args.webroot.rstrip('/')}/{fname}"
    url = f"{args.site_url.rstrip('/')}/{fname}"

    client = connect(args)
    sftp = client.open_sftp()
    try:
        with sftp.file(remote, "w") as f:
            f.write(PHP_ENDPOINT.replace("__TOKEN__", token))
        print(f"Deployed endpoint: {url}\n")

        base = f"{url}?token={urllib.parse.quote(token)}"
        # Always report the count first.
        try:
            total = http_json(f"{base}&action=count", context).get("total", 0)
        except EndpointError as e:
            sys.exit(str(e))
        print(f"Image attachments in WordPress: {total:,}")
        if args.action == "count":
            return

        target = total if args.all else min(args.limit + args.start_offset, total)
        offset = max(0, args.start_offset)
        print(f"Regenerating thumbnails from offset {offset:,} up to {target:,} "
              f"(batches of ~{args.batch_seconds:.0f}s)...\n")
        done = errors = 0
        t0 = time.time()
        while offset < target:
            try:
                r = http_json_retry(f"{base}&action=regen&offset={offset}"
                                    f"&seconds={args.batch_seconds}", context)
            except EndpointError as e:
                sys.stdout.write("\n")
                print(f"Aborted at offset {offset} after retries: {e}")
                print(f"Resume with:  python3 {os.path.basename(__file__)} regen "
                      f"--all --start-offset {offset}")
                break
            done += r.get("done", 0)
            errors += len(r.get("errors", []))
            offset = r.get("next_offset", offset)
            if args.verbose:
                for it in r.get("items", []):
                    ts = time.strftime("%Y-%m-%d %H:%M:%S")
                    if it.get("error"):
                        print(f"{ts}  ✗ #{it['id']:>6}  {it['file'][:46]:46}  {it['error']}")
                    else:
                        sizes = ", ".join(it.get("sizes", [])[:6])
                        extra = "" if it.get("n", 0) <= 6 else f" +{it['n']-6} more"
                        print(f"{ts}  ✓ #{it['id']:>6}  {it['file'][:46]:46}  "
                              f"{it.get('w',0)}×{it.get('h',0)}  →  {it.get('n',0)} sizes"
                              f"  [{sizes}{extra}]")
            rate = done / max(1e-6, time.time() - t0)
            eta = (target - offset) / max(1e-6, rate) / 60
            ts = time.strftime("%Y-%m-%d %H:%M:%S")
            line = (f"{ts}  ── {min(offset, target):,}/{target:,} | {done:,} ok, "
                    f"{errors} err | {rate:.1f}/s | ~{eta:.0f} min left ──")
            if args.verbose:
                print(line, flush=True)
            else:
                sys.stdout.write("\r\033[K" + line)
                sys.stdout.flush()
            if not r.get("has_more") or r.get("processed", 0) == 0:
                break
        sys.stdout.write("\n")
        print(f"\nDone. Regenerated {done:,} attachments, {errors} errors.")
    finally:
        try:
            sftp.remove(remote)
            print(f"Removed endpoint {fname}.")
        except Exception as e:
            print(f"WARNING: could not remove {remote}: {e}\n  Delete it manually!")
        client.close()


if __name__ == "__main__":
    main()
