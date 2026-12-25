# Manual: WordPress media cleanup

This manual uses Simplified Technical English.

## Purpose

These scripts keep the media library of a WordPress site small and complete. The host can have SSH shell access disabled. The host must allow SFTP. Run the scripts by hand on your computer.

## Before you start

- Install Python 3 and `paramiko`. Install `Pillow` for `resize`.
- For `optimize_uploads.sh`, install ImageMagick. `pngquant` is optional.
- Get an SSH private key from the hosting panel.
- Back up the site.

## Configure

1. Copy `Keys/.env.example` to `.env` beside the scripts.
2. Set the host, the user and the key path.
3. Set `APK_SITE_URL` and `APK_WEBROOT`. They have no default.

WARNING: Do not commit `.env`. It can hold a passphrase.

## Operate

1. Run `python3 wp_media.py scan --dimensions 200`. This reads the server.
2. Run `python3 wp_media.py plan`. This works offline.
3. Copy the uploads folder to your computer.
4. Run `python3 wp_media.py resize --src LOCAL --dst STAGING --dry-run`.
5. Run the same command again without `--dry-run`.
6. Run `python3 wp_media.py upload --src STAGING --dest SERVER_UPLOADS`. This only shows a preview.

CAUTION: The next step replaces files on the live site. Test a small batch first with `--limit`.

7. Add `--commit` to upload.

CAUTION: `regen --limit 20` can rebuild up to 500 images, because the script checks the limit only between requests. Use it on a site that you can restore.

8. Run `python3 wp_regen_thumbs.py regen --all` to rebuild the thumbnails.
9. Run `python3 wp_validate_thumbs.py` to find missing files.

## Other tools

| Command | Function |
|---|---|
| `python3 generate_gallery.py` | Writes `gallery.html` with all images. |
| `python3 check_mail.py` | Lists the mail folders. Read only. |
| `python3 check_sftp.py` | Shows the mail account files. Read only. |
| `bash optimize_uploads.sh --dry-run DIR` | Shows the local images over 1 MB. |

## Screen

The tools use the terminal. The picture shows the output of `--help`. The picture does not show the library warnings.

![Help output](../%F0%9F%93%B8Shots/wp-media-help.png)

## Troubleshooting

| Problem | Cause | Action |
|---|---|---|
| "Missing dependency: paramiko" | The library is absent. | Install `paramiko`. |
| "APK_SITE_URL ... not set" | No site is configured. | Set the value in `.env`. |
| Exit code 2 to 6 from a check tool | 2 key, 3 name, 4 network, 5 login, 6 handshake. | Read the printed checks. |
| "TLS certificate for this site is invalid" | The certificate does not match. | Correct the certificate. Use `--insecure` only if you accept the risk. |
| "could not remove ... Delete it manually!" | The temporary PHP file stays on the server. | Delete the file now. |
| "Did not return JSON" | WordPress has an error. | Read the server error log. |

## Limits

- There are no tests.
- `generate_gallery.py` gives no warning if it cannot delete its PHP file. Check the web root after a run.
- The gallery does not escape image titles. Open only galleries of your own site.
- The scripts accept the host key of a new server without a question.
- `check_mail.py` and `check_sftp.py` accept only RSA keys.
