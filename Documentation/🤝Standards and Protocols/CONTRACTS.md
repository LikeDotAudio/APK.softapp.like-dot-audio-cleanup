# Contracts

## Command lines

"SSH arguments" are `--host --port --user --key`; their defaults come from `APK_SSH_*`; the port default is 22.

| Command | Arguments (default) | Kept by |
|---|---|---|
| `wp_media.py` (no subcommand) | prints help | `wp_media.py:877-888` |
| `wp_media.py scan` | SSH arguments, `--password`, `--uploads` (`APK_UPLOADS`, else `public_html/wp-content/uploads`), `--out envelope`, `--dimensions 0`, `--big-mb 1.0` | `wp_media.py:804-832` |
| `wp_media.py plan` | `--envelope envelope.json`, `--max-dim 2560`, `--min-mb 0.5`, `--unknown-ratio 0.5`, `--out resize_plan` | `wp_media.py:834-841` |
| `wp_media.py resize` | `--src`, `--dst`, `--max-dim 2560`, `--jpeg-quality 82`, `--min-mb 0.5`, `--max-size-mb 0` (0 = no cap), `--limit 0`, `--dry-run` | `wp_media.py:843-860` |
| `wp_media.py upload` | SSH arguments, `--password`, `--src`, `--dest`, `--commit` (without it: preview), `--limit 0` | `wp_media.py:862-873` |
| `wp_regen_thumbs.py count\|regen` | SSH arguments, `--site-url`, `--webroot`, `--limit 0`, `--all`, `--batch-seconds 20`, `--insecure`, `--start-offset 0`, `-v/--verbose`. `regen` needs `--all` or `--limit` | `wp_regen_thumbs.py:201-226` |
| `wp_validate_thumbs.py` | SSH arguments, `--site-url`, `--webroot`, `--batch-seconds 20`, `--insecure` | `wp_validate_thumbs.py:211-225` |
| `generate_gallery.py` | SSH arguments, `--site-url`, `--webroot`, `--insecure`, `--out gallery.html` | `generate_gallery.py:153-162` |
| `check_mail.py`, `check_sftp.py` | SSH arguments | `check_mail.py:79-84`, `check_sftp.py:89-94` |
| `optimize_uploads.sh` | `[--dry-run] UPLOADS_DIR [BACKUP_DIR]`; `--dry-run` must be first | `optimize_uploads.sh:11-28` |

## Environment and `.env`

Each Python script reads `.env` in its own folder: `KEY=VALUE` lines, `#` comments, outer quotes removed. A variable that is already set in the environment wins (`wp_media.py:58-69`). The template is `Keys/.env.example`.

| Name | Used for | Kept by |
|---|---|---|
| `APK_SSH_HOST`, `APK_SSH_PORT`, `APK_SSH_USER`, `APK_SSH_KEY` | SSH login; key default `~/.ssh/id_rsa` | `wp_media.py:804-812`, `check_mail.py:53-84` |
| `APK_SSH_PASSPHRASE` | key passphrase | `wp_media.py:98`, `wp_regen_thumbs.py:131` |
| `APK_SSH_PASSWORD` | password login in `wp_media.py` only (with `--password`, or when no key is named) | `wp_media.py:95-97` |
| `APK_UPLOADS` | server uploads folder for `scan` | `wp_media.py:825` |
| `APK_SITE_URL`, `APK_WEBROOT` | site and document root; no default, the tool stops | `wp_regen_thumbs.py:178-197` |
| `APK_LOCAL_UPLOADS`, `APK_REUPLOAD_DIR`, `APK_SERVER_UPLOADS` | defaults of `--src`, `--dst`/upload `--src`, `--dest` | `wp_media.py:845-868` |
| `UPLOADS`, `BACKUP`, `LIST` | `optimize_uploads.sh` only; it does not read `.env` | `optimize_uploads.sh:22, 28, 33-38` |
| `SHORTPIXEL_API_KEY` | in the template; no script reads it | `Keys/.env.example:36-38` |

## Files

| File | Content | Kept by |
|---|---|---|
| `<out>.csv` (scan) | `folder, filename, size_bytes, size_human, mtime, category, attachment, width, height, path` | `wp_media.py:336-352` |
| `<out>.json` (scan) | `{summary:{total_files, total_bytes, by_category:{<name>:{count,bytes}}, resize_candidates, reclaimable_bytes_estimate, top_files, top_attachments:[{attachment,bytes}]}, files:[{path,size,mtime,category,attachment,width,height}]}`; `plan` reads `files` | `wp_media.py:369-370, 418-427, 458-459, 489-490` |
| `category` values | `thumbnail` (`-WxH` or `-WxH-c`), `scaled` (`-scaled`), `original`, `other` | `wp_media.py:288-333` |
| `resize_plan.csv` | `path, current_dims, current_bytes, target_dims, est_new_bytes, est_saved_bytes, confidence` (`measured`, `estimated`) | `wp_media.py:467-506` |
| resize output | same relative paths under `--dst`; types `.jpg .jpeg .png .webp`; thumbnails skipped; uses Pillow and, if present, `pngquant` | `wp_media.py:534-546, 652-694` |
| `gallery.html` | one block for each image; names and URLs are written without HTML escape | `generate_gallery.py:222-239` |
| `optimize_log.tsv` | beside the script; `path, kind (orig, thumb or extension), before, after, saved_pct, status` (`ok`, `OVER_CAP`, `SKIPPED_manual`); cap 1 048 576 bytes, long edge 2560 | `optimize_uploads.sh:29-31, 42, 87, 124` |
| backup tree | default `<UPLOADS_DIR>_ORIGINAL_backup`; each file copied once | `optimize_uploads.sh:28, 96-97` |

## Temporary PHP endpoints

The script writes the file to `APK_WEBROOT` by SFTP, calls `APK_SITE_URL/<file>?token=...`, and removes the file in a `finally` block. A wrong token gives HTTP 403. The names are `regen_<16 hex>.php`, `val_<16 hex>.php`, `gal_<16 hex>.php` (`wp_regen_thumbs.py:228-231, 294-300`; `wp_validate_thumbs.py:227-230`; `generate_gallery.py:166-169`).

| Endpoint | Query | JSON answer | Kept by |
|---|---|---|---|
| regen | `token, action=count\|regen, offset, seconds, batch=500` | `{total}` or `{processed, done, errors[], items[{id,file,w,h,n,sizes[]} or {id,file,error}], next_offset, has_more}` | `wp_regen_thumbs.py:44-107` |
| validate | `token, action=count\|validate, offset, seconds, batch=500` | `{total}` or `{processed, missing_original[], missing_meta[], missing_sizes[], missing_physical[], next_offset, has_more}` | `wp_validate_thumbs.py:38-118` |
| gallery | `token, offset` | `{items[{file, medium, full, thumb}], has_more, next_offset}` | `generate_gallery.py:32-73` |

The client waits 120 s for each request and tries four times (`wp_regen_thumbs.py:145-175`).

## Remote paths read

`check_mail.py:91-92`: `ls -la ~/mail/`, `find ~/mail -maxdepth 2 -type d`. `check_sftp.py:102-107`: `.cpanel/`, `.cpanel/email_accounts.json`, `.cpanel/email_accounts.yaml`, `etc/<domain>/` and `etc/<domain>/passwd` for `apkaudio.com` and `ageofelectric.ca` (the domain names are in the source).

## Exit codes

| Code | Meaning | Kept by |
|---|---|---|
| 2, 3, 4, 5, 6 | key, DNS, network, authentication, handshake (`check_mail.py`, `check_sftp.py`) | `ssh_problems.py:13-18, 39` |
| 2 | bad arguments of `optimize_uploads.sh` | `optimize_uploads.sh:23-26, 34` |
| 1 | other refusals (`sys.exit` with a message) | `wp_media.py:103, 118, 487` |

## Exported interface

`ssh_problems.explained(args, key_path=None, stage="connect")` (context manager; `args` needs `user, host, port`) and `ssh_problems.open_socket(host, port, timeout=30)` (`ssh_problems.py:53-68`). `wp_media.Connection(host, port, user, key, password, passphrase)` with `run`, `stream`, `sftp` (`wp_media.py:75-170`).

## External interfaces

SSH and SFTP (paramiko; an unknown host key is accepted, `wp_media.py:106`), HTTPS (`--insecure` stops certificate verification), WordPress `wp-load.php`, `get_posts`, `get_attached_file`, `wp_generate_attachment_metadata`, `wp_update_attachment_metadata`, `wp_get_attachment_metadata`, `wp_get_attachment_image_url`. `optimize_uploads.sh` uses ImageMagick `convert` and `identify`, `pngquant` when present, GNU `stat`.

## Launcher card

`display.json:2-6`: name "Manager Like Dot Audio Cleanup", category MANAGER, icon, description, tech `folder`, no entry.

## Audit coverage

Read line by line: `wp_media.py`, `wp_regen_thumbs.py`, `wp_validate_thumbs.py`, `generate_gallery.py` (to line 261), `check_mail.py`, `check_sftp.py`, `ssh_problems.py`, `optimize_uploads.sh`, `Keys/.env.example`, `display.json`, `.gitignore`, `README.md`, this page. Not read: the other generated pages under `Documentation/` and the screenshots. No script was run.
