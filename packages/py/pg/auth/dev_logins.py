"""`python app.py dev-logins [--email a@tivor.local ...]`: give the synthetic seed people a fresh dev login.

For each person (default: every user whose email ends in `@tivor.local`, i.e. the synthetic seed people) this
generates a new random password and a new code secret, stores only the password's hash, and prints the email,
password, code secret and the otpauth:// link ONCE. Add the secret to an authenticator app (or paste the link
into a QR generator). Running it again replaces the old logins. Refuses outside local development, and refuses
any email that is not a synthetic `.local` address.
"""

from __future__ import annotations

import argparse
import sys

from pg.auth import provider
from pg.auth.dev_stub import provision
from pg.auth.totp import otpauth_uri
from pg.db.connect import connect


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python app.py dev-logins")
    parser.add_argument("--email", action="append", help="only this person (repeatable)")
    args = parser.parse_args(argv)
    provider()                                       # refuses when PG_ENV is staging or production
    with connect() as conn:
        if args.email:
            bad = [e for e in args.email if not e.lower().endswith(".local")]
            if bad:
                print(f"Refused: dev logins are only for synthetic .local people ({', '.join(bad)}).")
                return 1
            rows = conn.execute("SELECT id::text, email::text FROM users WHERE email = ANY(%s) ORDER BY email",
                                (args.email,)).fetchall()
        else:
            rows = conn.execute("SELECT id::text, email::text FROM users WHERE email::text LIKE %s ORDER BY email",
                                ("%@tivor.local",)).fetchall()
        if not rows:
            print("No synthetic people found. Run:  python app.py seed")
            return 1
        logins = [(email, *provision(conn, uid)) for uid, email in rows]
    print("Dev logins (shown once; run again to replace them). Add each code secret to an authenticator app.\n")
    for email, password, secret in logins:
        print(f"  {email}\n    password     {password}\n    code secret  {secret}\n"
              f"    app link     {otpauth_uri(secret, email)}\n")
    return 0


def code_main(argv: list[str] | None = None) -> int:
    """`python app.py dev-code [email]`: the current 6-digit sign-in code of a synthetic person (local only), so a
    developer can sign in without an authenticator app. Default: analyst@tivor.local."""
    import time

    from pg.auth.totp import code_at

    provider()                                       # refuses when PG_ENV is staging or production
    email = (argv or ["analyst@tivor.local"])[0]
    if not email.lower().endswith(".local"):
        print(f"Refused: dev codes are only for synthetic .local people ({email}).")
        return 1
    with connect() as conn:
        row = conn.execute("""SELECT d.totp_secret FROM dev_users d JOIN users u ON u.id = d.user_id
                              WHERE u.email = %s""", (email,)).fetchone()
    if row is None or not row[0]:
        print(f"{email} has no dev login yet. Run:  python app.py dev-logins")
        return 1
    now = int(time.time())
    print(f"{email}: {code_at(row[0], now)}  (valid for about {30 - now % 30} more seconds)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
