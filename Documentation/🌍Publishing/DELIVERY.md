# Delivery — MANAGER.LikeDotAudio-Cleanup

How it is built, shipped and where it lands. ← [Wiki home](../README.md)

- **Built:** nothing is built. The scripts are plain Python 3 (`paramiko` required) and bash (ImageMagick `convert`, and `pngquant` when present).
- **Shipped:** as source in its own Git repository, `LikeDotAudio/APK.softapp.like-dot-audio-cleanup`, mounted in the monorepo as a submodule at `PODS/POD.THIN/Softapps/MANAGEMENT_AND_UTILITIES/MANAGER.LikeDotAudio-Cleanup`.
- **No image.** No Dockerfile reads this folder. Since PLAN-3422.01 the web image does not serve its `.py` files either: `.dockerignore` drops Softapps Python, and web-static answers 404 for `.py`/`.sh`. The launcher lists the card (`display.json`) but has nothing to open.
- **Where it runs:** on an operator's workstation, with a `.env` that names exactly one site. Each run reaches that site over SSH/SFTP and HTTPS and leaves no file behind on the server.
- **Secrets:** `.env` and SSH keys are gitignored. Nothing secret travels with the repository.
- **Tested:** no unit tests. `.apk.scripts/smoke.py` checks that HEAD is on origin — PASS 1/1 on 2026-10-31 ([SMOKE](../%F0%9F%A7%A9Manual%20and%20Artifacts/SMOKE.md)).

## Delivered 2026-11-05

From this repository's own commits (the commit message is the record):

- feat: ssh_problems — SFTP/mail connection failures said plainly, with exit codes, never a secret (`53d8c63`)

## Delivered from the 2026-10-30 audit

- **CC-06 wiki (LOOSE-sdk-manager-likedotaudio-cleanup)** — the lane indexes list PRINCIPLES, ARCHITECTURE and this page, and the smoke result is recorded in the manual lane and on the README (2e975e6).

## Releases
- **Released `2.0.0`, tag `v2.0.0`** (2026-11-01, ROAD-3452, the owner's V2) — no SDK pin; every manifest says 2.0.0; GitHub release `v2.0.0`.
