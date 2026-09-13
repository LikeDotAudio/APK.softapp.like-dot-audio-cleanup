#!/usr/bin/env python3
# Part of the APK.audio project — http://APK.audio — made by Anthony Kuzub
# MIT Licence. Free, for everyone, for ever. Full text in LICENSE at the root.
"""
wp_validate_thumbs.py — validate WordPress thumbnails on a jailed cPanel host.

This script:
  1. SFTP-uploads a tiny, token-protected PHP endpoint into the site webroot.
  2. Triggers it over HTTPS in time-boxed batches. The endpoint scans
     attachments, checks if metadata exists, and checks if the physical files
     (both original and resized versions) actually exist on disk.
  3. Deletes the PHP endpoint when finished.

Config comes from .env (APK_SSH_*, APK_SITE_URL, APK_WEBROOT). CLI flags override.

Usage:
  python3 wp_validate_thumbs.py          # validate all images in batches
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
/* Temporary thumbnail-validation endpoint. Safe to delete. */
$TOKEN = '__TOKEN__';
if (!isset($_GET['token']) || !hash_equals($TOKEN, (string)$_GET['token'])) {
    http_response_code(403);
    header('Content-Type: application/json');
    echo json_encode(array('error' => 'forbidden'));
    exit;
}
define('WP_USE_THEMES', false);
require __DIR__ . '/wp-load.php';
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

$scanned = 0;
$missing_original = array();
$missing_meta = array();
$missing_sizes = array();
$missing_physical = array();

foreach ($ids as $id) {
    $file = get_attached_file($id);
    if (!$file || !file_exists($file)) {
        $missing_original[] = $id;
    } else {
        $meta = wp_get_attachment_metadata($id);
        if (empty($meta) || !is_array($meta)) {
            $missing_meta[] = $id;
        } else if (empty($meta['sizes']) || !is_array($meta['sizes'])) {
            $missing_sizes[] = $id;
        } else {
            $base_directory = dirname($file);
            $has_missing_physical = false;
            foreach ($meta['sizes'] as $size => $info) {
                if (!empty($info['file'])) {
                    $size_file = $base_directory . '/' . $info['file'];
                    if (!file_exists($size_file)) {
                        $has_missing_physical = true;
                        break;
                    }
                }
            }
            if ($has_missing_physical) {
                $missing_physical[] = $id;
            }
        }
    }
    
    $scanned++;
    if ((microtime(true) - $start) > $budget) break;
}
$has_more = (count($ids) > 0) && (($scanned < count($ids)) || (count($ids) === $batch));
echo json_encode(array(
    'processed' => $scanned,
    'missing_original' => $missing_original,
    'missing_meta' => $missing_meta,
    'missing_sizes' => $missing_sizes,
    'missing_physical' => $missing_physical,
    'next_offset' => $offset + $scanned,
    'has_more' => $has_more
));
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
    ap = argparse.ArgumentParser(description="Validate WordPress thumbnails over SSH+HTTPS.")
    ap.add_argument("--host", default=os.environ.get("APK_SSH_HOST"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("APK_SSH_PORT", 22)))
    ap.add_argument("--user", default=os.environ.get("APK_SSH_USER"))
    ap.add_argument("--key", default=os.environ.get("APK_SSH_KEY"))
    ap.add_argument("--site-url", default=os.environ.get("APK_SITE_URL"))
    ap.add_argument("--webroot", default=os.environ.get("APK_WEBROOT"))
    ap.add_argument("--batch-seconds", type=float, default=20.0,
                    help="server-side time budget per HTTP request")
    ap.add_argument("--insecure", action="store_true")
    args = ap.parse_args()
    require_site(args, "wp_validate_thumbs.py")
    context = ssl._create_unverified_context() if args.insecure else None
    if not (args.host and args.user):
        sys.exit("Missing SSH host/user (set APK_SSH_* in .env).")

    token = secrets.token_urlsafe(24)
    fname = f"val_{secrets.token_hex(8)}.php"
    remote = f"{args.webroot.rstrip('/')}/{fname}"
    url = f"{args.site_url.rstrip('/')}/{fname}"

    client = connect(args)
    sftp = client.open_sftp()
    try:
        with sftp.file(remote, "w") as f:
            f.write(PHP_ENDPOINT.replace("__TOKEN__", token))
        print(f"Deployed endpoint: {url}\n")

        base = f"{url}?token={urllib.parse.quote(token)}"
        
        try:
            total = http_json(f"{base}&action=count", context).get("total", 0)
        except EndpointError as e:
            sys.exit(str(e))
            
        print(f"Total image attachments in DB: {total:,}")
        
        offset = 0
        total_scanned = 0
        all_missing_original = []
        all_missing_meta = []
        all_missing_sizes = []
        all_missing_physical = []

        print(f"Validating {total:,} attachments in batches...")
        t0 = time.time()
        
        while offset < total:
            try:
                r = http_json_retry(f"{base}&action=validate&offset={offset}&seconds={args.batch_seconds}", context)
            except EndpointError as e:
                print(f"\nAborted at offset {offset} after retries: {e}")
                break
                
            scanned = r.get("processed", 0)
            if scanned == 0:
                break
                
            total_scanned += scanned
            all_missing_original.extend(r.get("missing_original", []))
            all_missing_meta.extend(r.get("missing_meta", []))
            all_missing_sizes.extend(r.get("missing_sizes", []))
            all_missing_physical.extend(r.get("missing_physical", []))
            
            offset = r.get("next_offset", offset)
            rate = total_scanned / max(1e-6, time.time() - t0)
            eta = (total - total_scanned) / max(1e-6, rate) / 60
            
            sys.stdout.write(f"\r\033[K── {total_scanned:,}/{total:,} checked | "
                             f"{len(all_missing_original)} miss orig, "
                             f"{len(all_missing_meta)} miss meta, "
                             f"{len(all_missing_sizes)} miss sizes, "
                             f"{len(all_missing_physical)} miss files | "
                             f"{rate:.1f}/s | ~{eta:.0f} min left ──")
            sys.stdout.flush()
            
            if not r.get("has_more"):
                break
                
        print("\n\nValidation Complete.")
        print(f"Scanned {total_scanned:,} attachments in {time.time() - t0:.1f}s.")
        print("-" * 50)
        print(f"Missing Original Source File : {len(all_missing_original)}")
        print(f"Missing DB Metadata          : {len(all_missing_meta)}")
        print(f"Missing Sizes in Metadata    : {len(all_missing_sizes)}")
        print(f"Missing Physical Size Files  : {len(all_missing_physical)}")
        print("-" * 50)
        
        if any([all_missing_original, all_missing_meta, all_missing_sizes, all_missing_physical]):
            print("To see affected IDs, you can modify the script to print the arrays or write them to a JSON file.")
        else:
            print("All attachments passed validation!")
            
    finally:
        try:
            sftp.remove(remote)
            print(f"\nRemoved endpoint {fname}.")
        except Exception as e:
            print(f"WARNING: could not remove {remote}: {e}\n  Delete it manually!")
        client.close()


if __name__ == "__main__":
    main()
