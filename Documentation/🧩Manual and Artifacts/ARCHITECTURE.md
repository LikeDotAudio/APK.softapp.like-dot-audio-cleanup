# Architecture — MANAGER.LikeDotAudio-Cleanup

How to use it, and how it works inside. ← [Wiki home](../README.md) · the rules it keeps: [PRINCIPLES](../%F0%9F%8F%9BPhilosophy/PRINCIPLES.md)

## The parts

| Part | Kind | Talks to | Changes the server? |
|---|---|---|---|
| `wp_media.py` | Python CLI with four subcommands: `scan`, `plan`, `resize`, `upload` | the host over SSH/SFTP (paramiko) | only `upload --commit` (it replaces files) |
| `wp_regen_thumbs.py` | Python CLI: `count`, `regen` | SFTP to upload a PHP endpoint, then HTTPS to call it | yes: thumbnails and attachment metadata |
| `wp_validate_thumbs.py` | Python CLI | same endpoint pattern | no (endpoint uploaded, then deleted) |
| `generate_gallery.py` | Python CLI → `gallery.html` | same endpoint pattern | no (endpoint uploaded, then deleted) |
| `check_mail.py`, `check_sftp.py` | read-only account probes | SSH `ls`/`find` over `~/mail/`; SFTP over `.cpanel/` and per-domain `etc/` | no |
| `optimize_uploads.sh` | bash, local files only (ImageMagick `convert`, `pngquant` if present) | the workstation's copy of `uploads/` | no |
| `Keys/.env.example` | the configuration template | — | — |

## Configuration

Copy `Keys/.env.example` to `.env` beside the scripts. It holds `APK_SSH_HOST`, `APK_SSH_PORT`, `APK_SSH_USER`, `APK_SSH_KEY`, `APK_SSH_PASSPHRASE` and `APK_SSH_PASSWORD`, plus `APK_UPLOADS`. It must also set `APK_SITE_URL` and `APK_WEBROOT`, which have no default. `wp_media.py` also reads `APK_LOCAL_UPLOADS`, `APK_REUPLOAD_DIR` and `APK_SERVER_UPLOADS`. Environment variables and CLI flags override `.env`, and every script answers `--help`.

## The media pipeline (how a library gets smaller)

```
server uploads/ ──scan──▶ envelope.csv/.json        (SFTP walk + image header sniffing, read-only)
                 └─plan──▶ resize_plan.csv           (offline: what would shrink, and by how much)
local uploads/ ──resize─▶ staging/                   (offline copies; --max-size-mb caps each file)
staging/ ──upload──────▶ server uploads/            (preview; --commit replaces files)
                 └─regen ▶ thumbnails + metadata     (WordPress rebuilds them itself)
                 └─validate ▶ report of attachments missing metadata or files
```

1. `scan` walks `wp-content/uploads` over SFTP. It reads only the first 128 KiB of each image to get its dimensions (`read_dimensions()`, with JPEG/PNG/GIF/WebP header parsers) and writes an inventory.
2. `plan` reads that inventory offline and writes a dry-run resize plan.
3. `resize` makes resized copies of a local uploads tree in a staging directory. `resize_to_cap()` resizes to the maximum dimension, then lowers quality (and, if needed, dimensions) until each file fits the cap.
4. `upload` sends the staging tree over the server's files. Without `--commit` it only prints what it would do; `--limit N` sends a test batch first.
5. `wp_regen_thumbs.py regen` rebuilds thumbnails and metadata (see the endpoint pattern below).
6. `wp_validate_thumbs.py` reports any attachment still missing metadata or files.

`optimize_uploads.sh [--dry-run] UPLOADS_DIR [BACKUP_DIR]` is the local alternative to steps 3–4. It shrinks every image under 1 MB in place: originals may downscale to 2560 px, while thumbnails keep their size. It backs each file up first and keeps a result only if it is smaller, logging to `optimize_log.tsv`.

## The endpoint pattern (how code runs inside a host with no shell)

The host allows SFTP but no shell, so the WordPress tools put code on the server for the length of one run:

1. Generate a random file name (`regen_<hex>.php`, `val_<hex>.php`, `gal_<hex>.php`) and a random token (`secrets.token_urlsafe(24)`).
2. SFTP the PHP endpoint, with the token substituted in, into `APK_WEBROOT`.
3. Call it over HTTPS at `APK_SITE_URL/<file>?token=…&action=…&offset=…&seconds=…`. The endpoint refuses any request whose token fails `hash_equals`. It loads WordPress, works until its time budget runs out, and returns JSON with the next offset and `has_more`.
4. The client loops until `has_more` is false, retrying transient HTTP errors (`http_json_retry()`).
5. A `finally` deletes the endpoint, so nothing is left in the webroot even after an error or Ctrl-C.

## Outputs

`*.csv`, `*.json`, `*.html` and `optimize_log.tsv` are written beside the scripts and are gitignored by glob.

## Tests

There are none. Safety comes from the dry-run defaults, `--limit` and `validate`.
