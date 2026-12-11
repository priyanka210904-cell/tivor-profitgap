"""Local-dev rows the MCP server needs: the AI apps it accepts and who belongs to the demo client.

Called by `python app.py seed` (development-and-testing/scripts/seed.py). Safe to run more than once. Synthetic data only.
"""

from __future__ import annotations

from pg.db.connect import connect
from services.api import mock

from services.mcp.dev_config import DEV_OAUTH_CLIENTS   # (client_id, display name, vendor, org connector?, URIs)


def seed_mcp_dev() -> None:
    with connect() as conn:
        for client_id, name, vendor, org, redirects in DEV_OAUTH_CLIENTS:
            conn.execute(
                """INSERT INTO oauth_clients (client_id, display_name, vendor, registration, org_connector,
                                              redirect_uris, status, approved_by, approved_at)
                   VALUES (%s, %s, %s::vendor_t, 'pre_registered', %s, %s, 'approved', %s, now())
                   ON CONFLICT (client_id) DO NOTHING""",
                (client_id, name, vendor, org, redirects, mock.ADMIN_ID),
            )
        # 02 §5.6 default (CLAUDE.md §9.2 #26): every analyst and reviewer sees every client.
        conn.execute("""INSERT INTO settings (key, value) VALUES ('client_visibility', '"all_team"')
                        ON CONFLICT (key) DO NOTHING""")
        # The team works in India: demo people keep the 07:00-21:00 default, in IST, so dev claims are not
        # refused for "outside working hours" each morning (03 §7.2 is per person, in their own time zone).
        conn.execute("""UPDATE users SET working_hours = jsonb_set(working_hours, '{tz}', '"Asia/Kolkata"')
                        WHERE email LIKE '%%@tivor.local' AND working_hours->>'tz' = 'UTC'""")
        # Analyst and reviewer are members of the demo client (admins see every client anyway).
        for user_id, can_review in ((mock.ANALYST_ID, False), (mock.REVIEWER_ID, True)):
            conn.execute(
                """INSERT INTO client_members (client_id, user_id, can_review, added_by)
                   VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING""",
                (mock.CLIENT_ID, user_id, can_review, mock.ADMIN_ID),
            )
