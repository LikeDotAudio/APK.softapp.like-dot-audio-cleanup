# Character

A blunt site janitor. It refuses to guess which site it cleans, and it writes its scars into the comments.

## Voice

- `check_mail.py`: "NEVER hardcode a credential here."
- `check_mail.py`: "A passphrase was committed inline in this file until 2026-08-29 and the key it opened had to be rotated because git history keeps what it is told."
- `require_site()`: "a default that silently points at the wrong site is worse than one that refuses to start."
- `wp_media.py`: "No interactive terminal to read a secret."
- `ssh_problems.py`: "NEVER PRINTS A SECRET."
- `.gitignore`: "Widen the glob, do not add a fourth basename."

## Odd choices and scars

- PHP is uploaded, used and deleted, because the host gives no shell.
- Three tools once used a different default site from the rest. Now none has a default.
- A list of ignored output names was passed by one `--out` flag. 44.1 MB of output entered the index. The rule is now a glob.
- Errors from a key load are not echoed, because they can quote the file.
