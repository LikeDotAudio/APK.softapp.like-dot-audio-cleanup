#!/usr/bin/env python3
# Part of the APK.audio project — http://APK.audio — made by Anthony Kuzub
# MIT Licence. Free, for everyone, for ever. Full text in LICENSE at the root.
"""
check_sftp.py — read-only SFTP probe of the cPanel account's mail configuration.

Lists .cpanel/ and the per-domain etc/ directories over SFTP and prints the
email-account manifests it finds. It opens no shell: this account has SSH shell
access DISABLED, which is the same constraint wp_regen_thumbs.py is built around.

READ-ONLY. It must never write, rename or delete on the remote host — every call
below is listdir_attr() or open('r'), and it stays that way.

NEVER hardcode a credential here. Host, port, user, key path and passphrase all
come from .env (APK_SSH_*), whose template is Keys/.env.example; .env is
gitignored. A passphrase was committed inline in this file until 2026-08-29 and
the key it opened had to be rotated because git history keeps what it is told.

Usage:
  python3 check_sftp.py                    # uses .env
  python3 check_sftp.py --host … --user …  # flags override .env

Requires: paramiko. A failed connect (DNS, refused/timeout, login, key) prints
a plain problem with what to check and exits 2-6 — see ssh_problems.py.
"""

import argparse
import os
import sys

try:
    import paramiko
except ImportError:
    sys.exit("Missing dependency: paramiko\n  pip install paramiko")

from ssh_problems import explained, open_socket  # noqa: E402  (a failed connect is a plain problem, not a traceback)


def load_environment(path=".env"):
    """Read KEY=VALUE lines from .env beside this script. Real env wins."""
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
    key = os.path.expanduser(args.key or "~/.ssh/id_rsa")
    if not os.path.exists(key):
        sys.exit(f"Private key not found: {key}  (set APK_SSH_KEY in .env)")
    with explained(args, key, stage="key"):
        pkey = paramiko.RSAKey.from_private_key_file(
            key, password=os.environ.get("APK_SSH_PASSPHRASE") or None)
    with explained(args, key):
        transport = paramiko.Transport(open_socket(args.host, args.port))
        try:
            transport.connect(username=args.user, pkey=pkey)
        except BaseException:
            transport.close()
            raise
    return transport


def check_file(sftp, path):
    try:
        with sftp.open(path, 'r') as f:
            print(f"--- {path} ---")
            print(f.read().decode('utf-8').strip())
    except Exception as e:
        print(f"File {path} not found or error: {e}")


def list_dir(sftp, path):
    try:
        print(f"--- DIR: {path} ---")
        for fileattr in sftp.listdir_attr(path):
            print(fileattr.filename)
    except Exception as e:
        print(f"Dir {path} not found or error: {e}")


def main():
    load_environment()
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("--host", default=os.environ.get("APK_SSH_HOST"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("APK_SSH_PORT", 22)))
    ap.add_argument("--user", default=os.environ.get("APK_SSH_USER"))
    ap.add_argument("--key", default=os.environ.get("APK_SSH_KEY"))
    args = ap.parse_args()

    if not args.host or not args.user:
        sys.exit("Missing SSH host/user (set APK_SSH_* in .env).")

    transport = connect(args)
    try:
        sftp = paramiko.SFTPClient.from_transport(transport)
        list_dir(sftp, '.cpanel')
        check_file(sftp, '.cpanel/email_accounts.json')
        check_file(sftp, '.cpanel/email_accounts.yaml')
        for domain in ('apkaudio.com', 'ageofelectric.ca'):
            list_dir(sftp, f'etc/{domain}')
            check_file(sftp, f'etc/{domain}/passwd')
        sftp.close()
    except Exception as e:
        print("SFTP failed:", e)
    finally:
        transport.close()


if __name__ == "__main__":
    main()
