# Part of the APK.audio project — http://APK.audio — made by Anthony Kuzub
# MIT Licence. Free, for everyone, for ever. Full text in LICENSE at the root.
"""
ssh_problems.py — the common ways check_sftp.py / check_mail.py fail to reach the
host, said plainly with what to check, instead of a paramiko traceback.

    from ssh_problems import explained
    with explained(args, key, stage="key"):
        pkey = paramiko.RSAKey.from_private_key_file(key, password=...)
    with explained(args, key):
        client.connect(...)

Each failure prints one problem to stderr and exits with its own code:
    2  the key cannot be opened (missing passphrase, wrong passphrase, bad file)
    3  the host name does not resolve (DNS)
    4  the host refused, timed out or is unreachable
    5  the host answered but refused the login (authentication)
    6  the SSH handshake itself failed

NEVER PRINTS A SECRET. The message names the host, port, user and key PATH —
never the passphrase, never the key's contents, and never the exception text of
a key-loading error (which can quote the file).

Standard library + paramiko only (the scripts already require paramiko).
"""

import contextlib
import logging
import socket
import sys

import paramiko

# paramiko's transport thread logs its own traceback for a failed handshake;
# the problem printed below says it once, plainly.
logging.getLogger("paramiko").addHandler(logging.NullHandler())
logging.getLogger("paramiko").propagate = False

KEY, DNS, NETWORK, AUTH, HANDSHAKE = 2, 3, 4, 5, 6

REFUSED_CHECKS = (
    "Check APK_SSH_PORT: cPanel hosts often run SSH on a port other than 22.",
    "Check SSH/SFTP is enabled for the account and your IP is not blocked by the host's firewall.",
)


def _fail(code, title, *checks):
    lines = [f"Problem: {title}"] + [f"  - {c}" for c in checks]
    print("\n".join(lines), file=sys.stderr)
    sys.exit(code)


def open_socket(host, port, timeout=30):
    """A connected TCP socket, so a refused/timed-out connect is a plain OSError
    (paramiko.Transport((host, port)) folds it into an SSHException string)."""
    return socket.create_connection((host, port), timeout=timeout)


@contextlib.contextmanager
def explained(args, key_path=None, stage="connect"):
    """Turn a connect-time failure into a plain problem and an exit code.
    stage="key" wraps loading the private key: there, any paramiko or
    cryptography error means the key would not open."""
    try:
        yield
    except Exception as err:  # dispatched below; anything unknown is re-raised
        _explain(err, args, key_path, stage)
        raise


def _explain(err, args, key_path, stage):
    where = f"{args.user}@{args.host}:{args.port}"
    if isinstance(err, paramiko.PasswordRequiredException):
        _fail(KEY, f"the private key {key_path} is encrypted and no passphrase was given",
              "Set APK_SSH_PASSPHRASE in .env (template: Keys/.env.example).")
    if stage == "key" and isinstance(err, (paramiko.SSHException, ValueError, TypeError)):
        # Never echo err: a key-loading message can quote the file.
        _fail(KEY, f"the private key {key_path} could not be opened",
              "Check APK_SSH_PASSPHRASE is this key's passphrase.",
              "Check APK_SSH_KEY points at an RSA private key (not the .pub file).")
    if isinstance(err, paramiko.AuthenticationException):
        _fail(AUTH, f"{where} refused the login",
              "Check APK_SSH_USER is the cPanel account name, not an email address.",
              f"Check the public half of {key_path} is authorised in cPanel > SSH Access > Manage Keys.",
              "Check the key is the current one (it was rotated 2026-08-29).")
    if isinstance(err, socket.gaierror):
        _fail(DNS, f"the host name {args.host!r} does not resolve",
              "Check APK_SSH_HOST in .env for a typo.",
              "Check this machine has working DNS / internet (try: getent hosts <host>).")
    if isinstance(err, (paramiko.ssh_exception.NoValidConnectionsError, ConnectionRefusedError)):
        # NoValidConnectionsError is SSHClient.connect's "refused on every address".
        _fail(NETWORK, f"{args.host} refused the connection on port {args.port}", *REFUSED_CHECKS)
    if isinstance(err, (socket.timeout, TimeoutError)):
        _fail(NETWORK, f"no answer from {args.host}:{args.port} in time",
              "Check the host and port in .env; a wrong port often just times out.",
              "Check your network or VPN, and whether the host blocks your IP after failed logins.")
    if isinstance(err, (paramiko.SSHException, EOFError)):
        _fail(HANDSHAKE, f"the SSH handshake with {args.host}:{args.port} failed ({type(err).__name__})",
              "Check the port is the host's SSH port, not a web or FTP port.",
              "Retry once; if it persists the host's SSH service may be down.")
    if isinstance(err, OSError):
        _fail(NETWORK, f"cannot reach {args.host}:{args.port} ({err.strerror or type(err).__name__})",
              "Check your network or VPN, and the host and port in .env.")
