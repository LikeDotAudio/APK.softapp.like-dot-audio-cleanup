#!/usr/bin/env python3
# Part of the APK.audio project — http://APK.audio — made by Anthony Kuzub
# MIT Licence. Free, for everyone, for ever. Full text in LICENSE at the root.
"""
check_mail.py — read-only survey of the cPanel account's ~/mail/ tree.

Lists ~/mail/ and its domain subdirectories so you can see which mailboxes exist
before pointing any other tool at them. cPanel keeps mail at
~/mail/<domain>/<account>/, which is the shape the second command below walks.

READ-ONLY. Every remote command here is `ls` or `find`; it must never run a
command that writes. If exec_command() ever grows a third caller, that caller
states why in a comment or it does not belong in this file.

NEVER hardcode a credential here. Host, port, user, key path and passphrase all
come from .env (APK_SSH_*), whose template is Keys/.env.example; .env is
gitignored. A passphrase was committed inline in this file until 2026-08-29 and
the key it opened had to be rotated because git history keeps what it is told.

Usage:
  python3 check_mail.py                    # uses .env
  python3 check_mail.py --host … --user …  # flags override .env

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

from ssh_problems import explained  # noqa: E402  (a failed connect is a plain problem, not a traceback)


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
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    with explained(args, key):
        client.connect(hostname=args.host, port=args.port, username=args.user,
                       pkey=pkey, timeout=30, allow_agent=False, look_for_keys=False)
    return client


def run(client, command, title):
    stdin, stdout, stderr = client.exec_command(command)
    print(f"--- {title} ---")
    print(stdout.read().decode())
    err = stderr.read().decode()
    if err.strip():
        print(err)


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

    client = connect(args)
    try:
        run(client, "ls -la ~/mail/", "~/mail/")
        run(client, "find ~/mail -maxdepth 2 -type d", "Mail directories")
    finally:
        client.close()


if __name__ == "__main__":
    main()
