# MANAGER.LikeDotAudio-Cleanup

> 📁 **Like Dot Audio Cleanup** — command-line housekeeping for the WordPress media library of a site on a jailed cPanel host (SSH shell disabled, SFTP allowed): inventory, plan, resize, re-upload, rebuild and validate thumbnails, plus two read-only account probes.

---

## 🧩 Architectural Role
* **Family**: Soft App — operator tooling (Python CLI scripts + one bash script; no GUI, no bus)
* **Category**: `MANAGEMENT_AND_UTILITIES` — website / repository management
* **Pipeline Stage**: maintenance — runs by hand against a website, outside the bench
* **Web Portal Entry**: none. The `display.json` card lists the tool but has no entry point, because there is nothing to open in a browser.

---

## ⚙️ Repository Overview
A standalone Git repository mounted at `PODS/POD.THIN/Softapps/MANAGEMENT_AND_UTILITIES/MANAGER.LikeDotAudio-Cleanup`.

| File | What it does | Touches the server? |
|---|---|---|
| `wp_media.py scan` | SSH/SFTP inventory of `wp-content/uploads` → `<out>.csv` / `.json` (default `envelope`) | read-only |
| `wp_media.py plan` | Offline: a dry-run resize plan from the envelope → `resize_plan.csv` | no |
| `wp_media.py resize` | Offline: resized copies of a local uploads tree into a staging dir; `--max-size-mb` caps each file; `--dry-run` | no |
| `wp_media.py upload` | SFTP the staging dir over the server uploads; a preview unless `--commit` | **writes** with `--commit` (replaces files) |
| `wp_regen_thumbs.py count \| regen` | Uploads a token-protected PHP endpoint into the webroot, calls WordPress's own `wp_generate_attachment_metadata()` over HTTPS in time-boxed batches, deletes the endpoint | **writes** (thumbnails + metadata) |
| `wp_validate_thumbs.py` | Same endpoint pattern; reports attachments whose metadata or files are missing | read-only (endpoint uploaded, then deleted) |
| `generate_gallery.py` | Same endpoint pattern; writes a lazy-loaded HTML gallery of every image (default `gallery.html`) | read-only (endpoint uploaded, then deleted) |
| `check_mail.py` | `ls` / `find` over `~/mail/` | read-only |
| `check_sftp.py` | SFTP listing of `.cpanel/` and per-domain `etc/` mail manifests | read-only |
| `optimize_uploads.sh [--dry-run]` | Local: forces every image under 1 MB in place (originals may downscale to 2560 px; thumbnails keep their size), backing each file up first and keeping a result only if smaller; log → `optimize_log.tsv` | no (local files) |

### Configuration
Copy `Keys/.env.example` to `.env` **beside the scripts** (gitignored) and fill it in: `APK_SSH_HOST`, `APK_SSH_PORT`, `APK_SSH_USER`, `APK_SSH_KEY`, `APK_SSH_PASSPHRASE`, `APK_SSH_PASSWORD`, `APK_UPLOADS`, and the two the WordPress tools **require with no default**, `APK_SITE_URL` and `APK_WEBROOT`. `wp_media.py` also reads `APK_LOCAL_UPLOADS`, `APK_REUPLOAD_DIR`, `APK_SERVER_UPLOADS`. Real environment variables and CLI flags override `.env`. Every script answers `--help`.

Requires `paramiko` (Python); `optimize_uploads.sh` needs ImageMagick `convert` and uses `pngquant` when present.

Generated outputs (`*.csv`, `*.json`, `*.html`, `optimize_log.tsv`) are gitignored by glob.

* **Tests**: none.
* **Remote Repository**: `https://github.com/LikeDotAudio/APK.softapp.like-dot-audio-cleanup.git`

---

## 🏛 Philosophy
The principles the code follows, and where it shows them:

- **No credential in source.** Host, user, key and passphrase come only from `.env`; the headers record why (a committed passphrase forced a key rotation). — `check_mail.py`, `check_sftp.py` (headers), `Keys/.env.example`
- **No default site.** The tools that delete or regenerate refuse to run without `APK_SITE_URL` / `APK_WEBROOT` (and `upload` without `--dest`), because this folder has served more than one install. — `Keys/.env.example`, `wp_media.py` (`task_upload`)
- **Preview before acting.** `plan` is a dry run by nature; `resize --dry-run`, `upload` without `--commit`, `optimize_uploads.sh --dry-run`, `regen --limit N` for a test batch. — `wp_media.py`, `wp_regen_thumbs.py`, `optimize_uploads.sh`
- **Leave nothing behind on the server.** Each temporary PHP endpoint is token-protected and removed in a `finally`. — `wp_regen_thumbs.py`, `wp_validate_thumbs.py`, `generate_gallery.py`
- **Keep going on an error.** `upload` records a failed or size-mismatched file and continues, summing problems at the end; `optimize_uploads.sh` keeps the original whenever the result is not smaller and marks `OVER_CAP` rather than stopping. — `wp_media.py` (`task_upload`), `optimize_uploads.sh`
- **Generated output is never committed** — a glob, not a list of names. — `.gitignore`
- **Where it does not hold:** the launcher card still calls this a generic "System & Repository Management component" (`display.json`). Full principles, with line pointers: [`Documentation/🏛Philosophy/PRINCIPLES.md`](Documentation/%F0%9F%8F%9BPhilosophy/PRINCIPLES.md); how it works inside: [`Documentation/🧩Manual and Artifacts/ARCHITECTURE.md`](Documentation/%F0%9F%A7%A9Manual%20and%20Artifacts/ARCHITECTURE.md).

**Docs:** [Manual](Documentation/%F0%9F%A7%A9Manual%20and%20Artifacts/MANUAL.md) · [Contracts](Documentation/%F0%9F%A4%9DStandards%20and%20Protocols/CONTRACTS.md) · [Character](Documentation/%F0%9F%8F%9BPhilosophy/CHARACTER.md) · [Development ideas](Documentation/%F0%9F%92%A1Notes%20and%20Ideas/DEVELOPMENT-IDEAS.md)

<!-- wiki:smoke -->
**Smoke test** — ✅ PASS 1/1 since 2026-10-30 22:18 EDT — [results](Documentation/%F0%9F%A7%A9Manual%20and%20Artifacts/SMOKE.md)
<!-- /wiki:smoke -->
