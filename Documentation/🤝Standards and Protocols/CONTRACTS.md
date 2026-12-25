# Contracts

## Command lines

| Command | Arguments | Kept by |
|---|---|---|
| `wp_media.py scan` | `--host --port --user --key --password --uploads --out --dimensions --big-mb` | `build_parser()` |
| `wp_media.py plan` | `--envelope --max-dim 2560 --min-mb 0.5 --unknown-ratio 0.5 --out resize_plan` | same |
| `wp_media.py resize` | `--src --dst --max-dim --jpeg-quality 82 --min-mb --max-size-mb --limit --dry-run` | same |
| `wp_media.py upload` | SSH arguments, `--src --dest --commit --limit` | same |
| `wp_regen_thumbs.py count\|regen` | `--limit --all --batch-seconds 20 --insecure --start-offset -v --site-url --webroot` | `main()` |
| `wp_validate_thumbs.py` | SSH arguments, `--site-url --webroot --batch-seconds --insecure` | `main()` |
| `generate_gallery.py` | SSH arguments, `--site-url --webroot --insecure --out gallery.html` | `main()` |
| `check_mail.py`, `check_sftp.py` | `--host --port --user --key` | `main()` |
| `optimize_uploads.sh` | `[--dry-run] UPLOADS_DIR [BACKUP_DIR]`; env `UPLOADS`, `BACKUP`, `LIST` | header |

## Environment and `.env`

`APK_SSH_HOST, APK_SSH_PORT, APK_SSH_USER, APK_SSH_KEY, APK_SSH_PASSPHRASE, APK_SSH_PASSWORD, APK_UPLOADS, APK_SITE_URL, APK_WEBROOT, APK_LOCAL_UPLOADS, APK_REUPLOAD_DIR, APK_SERVER_UPLOADS`. `SHORTPIXEL_API_KEY` is in the example and no script reads it. Real variables win over `.env`; command arguments win over both.

## Files

| File | Content |
|---|---|
| `<out>.csv` (scan) | `folder, filename, size_bytes, size_human, mtime, category, attachment, width, height, path` |
| `<out>.json` (scan) | `{summary, files[]}` |
| `resize_plan.csv` | `path, current_dims, current_bytes, target_dims, est_new_bytes, est_saved_bytes, confidence` |
| `optimize_log.tsv` | `path, kind, before, after, saved_pct, status` (`ok`, `OVER_CAP`, `SKIPPED_manual`) |

## Temporary PHP endpoints

Uploaded as `regen_<hex>.php`, `val_<hex>.php`, `gal_<hex>.php` to `APK_WEBROOT`; called at `APK_SITE_URL/<file>?token=...`; wrong token gives 403.

| Endpoint | Query | JSON answer |
|---|---|---|
| regen | `action=count\|regen, offset, seconds, batch=500` | `{total}` or `{processed, done, errors[], items[], next_offset, has_more}` |
| validate | `action=count\|validate, offset, seconds` | `{processed, missing_original[], missing_meta[], missing_sizes[], missing_physical[], next_offset, has_more}` |
| gallery | `offset` | `{items[{file, medium, full, thumb}], has_more, next_offset}` |

## Exit codes (`ssh_problems.py`)

2 key, 3 DNS, 4 network, 5 authentication, 6 handshake. `optimize_uploads.sh`: 2 on bad arguments.

## External interfaces

SSH and SFTP (paramiko), HTTPS, WordPress `wp_generate_attachment_metadata`, `wp_update_attachment_metadata`, `get_posts`.

## Launcher card

`display.json`: name "Manager Like Dot Audio Cleanup", category MANAGER, tech `folder`, no entry.
