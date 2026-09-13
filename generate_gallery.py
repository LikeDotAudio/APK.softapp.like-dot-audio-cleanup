#!/usr/bin/env python3
# Part of the APK.audio project — http://APK.audio — made by Anthony Kuzub
# MIT Licence. Free, for everyone, for ever. Full text in LICENSE at the root.
"""
generate_gallery.py — generates an HTML gallery of all WordPress images.

This script:
  1. Uploads a PHP endpoint via SFTP.
  2. Fetches attachment details (titles and URLs for medium, thumb, and full sizes) in batches.
  3. Generates a large HTML file with lazy-loaded images and links.
  4. Deletes the PHP endpoint.

Config comes from .env (APK_SSH_*, APK_SITE_URL, APK_WEBROOT).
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

PHP_ENDPOINT = r"""<?php
$TOKEN = '__TOKEN__';
if (!isset($_GET['token']) || !hash_equals($TOKEN, (string)$_GET['token'])) {
    http_response_code(403);
    exit;
}
define('WP_USE_THEMES', false);
require __DIR__ . '/wp-load.php';
header('Content-Type: application/json');
@set_time_limit(0);
@ini_set('memory_limit', '512M');

$offset = isset($_GET['offset']) ? intval($_GET['offset']) : 0;
$batch = 500;

$ids = get_posts(array('post_type' => 'attachment', 'post_mime_type' => 'image',
    'post_status' => 'inherit', 'fields' => 'ids', 'numberposts' => $batch,
    'offset' => $offset, 'orderby' => 'ID', 'order' => 'ASC'));

$items = array();
foreach ($ids as $id) {
    $file = basename(get_attached_file($id));
    $full = wp_get_attachment_image_url($id, 'full');
    $medium = wp_get_attachment_image_url($id, 'medium');
    if (!$medium) $medium = $full;
    $thumb = wp_get_attachment_image_url($id, 'thumbnail');
    if (!$thumb) $thumb = $full;

    $items[] = array(
        'file' => $file ? $file : get_the_title($id),
        'medium' => $medium,
        'full' => $full,
        'thumb' => $thumb
    );
}

echo json_encode(array(
    'items' => $items,
    'has_more' => count($ids) === $batch,
    'next_offset' => $offset + count($ids)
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
    except Exception as e:
        raise EndpointError(f"Request failed: {e}")
    try:
        return json.loads(body)
    except json.JSONDecodeError:
        raise EndpointError(f"Endpoint did not return JSON:\n{body[:800]}")

def http_json_retry(url, context=None, timeout=120, tries=4):
    for attempt in range(1, tries + 1):
        try:
            return http_json(url, context, timeout)
        except EndpointError as e:
            if attempt == tries: raise
            time.sleep(3 * attempt)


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
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=os.environ.get("APK_SSH_HOST"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("APK_SSH_PORT", 22)))
    ap.add_argument("--user", default=os.environ.get("APK_SSH_USER"))
    ap.add_argument("--key", default=os.environ.get("APK_SSH_KEY"))
    ap.add_argument("--site-url", default=os.environ.get("APK_SITE_URL"))
    ap.add_argument("--webroot", default=os.environ.get("APK_WEBROOT"))
    ap.add_argument("--insecure", action="store_true")
    ap.add_argument("--out", default="gallery.html", help="Output HTML file")
    args = ap.parse_args()
    require_site(args, "generate_gallery.py")
    context = ssl._create_unverified_context() if args.insecure else None

    token = secrets.token_urlsafe(24)
    fname = f"gal_{secrets.token_hex(8)}.php"
    remote = f"{args.webroot.rstrip('/')}/{fname}"
    url = f"{args.site_url.rstrip('/')}/{fname}"

    client = connect(args)
    sftp = client.open_sftp()
    
    html_header = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Image Gallery</title>
<style>
  body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background: #0f172a; color: #f8fafc; text-align: center; margin: 0; padding: 20px; }
  h1 { color: #38bdf8; margin-bottom: 30px; font-weight: 300; letter-spacing: 1px; }
  .img-container { margin: 20px auto; padding: 20px; background: #1e293b; border-radius: 12px; max-width: 800px; box-shadow: 0 4px 6px -1px rgba(0, 0, 0, 0.5); }
  img { max-width: 100%; height: auto; border-radius: 6px; display: block; margin: 0 auto; min-height: 200px; background: #334155; }
  .links { margin-top: 15px; display: flex; justify-content: center; gap: 20px; }
  a { color: #38bdf8; text-decoration: none; font-weight: 500; padding: 8px 16px; border: 1px solid #38bdf8; border-radius: 6px; transition: all 0.2s; }
  a:hover { background: #38bdf8; color: #0f172a; }
  .title { font-weight: 600; margin-bottom: 15px; font-size: 1.1em; word-break: break-all; color: #cbd5e1; }
</style>
</head>
<body>
<h1>WordPress Media Gallery</h1>
"""

    html_footer = """
</body>
</html>
"""

    try:
        with sftp.file(remote, "w") as f:
            f.write(PHP_ENDPOINT.replace("__TOKEN__", token))
        print(f"Deployed endpoint: {url}")

        base = f"{url}?token={urllib.parse.quote(token)}"
        
        offset = 0
        total_items = 0
        
        with open(args.out, "w", encoding="utf-8") as html_file:
            html_file.write(html_header)
            
            print("Fetching images in batches...")
            while True:
                try:
                    r = http_json_retry(f"{base}&offset={offset}", context)
                except EndpointError as e:
                    print(f"\nAborted at offset {offset}: {e}")
                    break
                    
                items = r.get("items", [])
                for item in items:
                    title = item.get("file", "Unknown")
                    medium = item.get("medium", "")
                    full = item.get("full", "")
                    thumb = item.get("thumb", "")
                    
                    html_file.write(f'''
<div class="img-container">
  <div class="title">{title}</div>
  <a href="{full}" target="_blank">
    <img loading="lazy" src="{medium}" alt="{title}">
  </a>
  <div class="links">
    <a href="{thumb}" target="_blank">Thumbnail</a>
    <a href="{full}" target="_blank">High Resolution</a>
  </div>
</div>
''')
                total_items += len(items)
                offset = r.get("next_offset", offset)
                sys.stdout.write(f"\rFetched {total_items:,} images...")
                sys.stdout.flush()
                
                if not r.get("has_more") or len(items) == 0:
                    break
                    
            html_file.write(html_footer)
            
        print(f"\n\nDone! Gallery with {total_items:,} images saved to {args.out}")
        print(f"Open file://{os.path.abspath(args.out)} in your browser.")
        
    finally:
        try:
            sftp.remove(remote)
        except:
            pass
        client.close()

if __name__ == "__main__":
    main()
