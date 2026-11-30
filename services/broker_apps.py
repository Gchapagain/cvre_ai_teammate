"""The apps a broker connects for messages on their Home page.

None of these is a live connection: LinkedIn, CoStar, LoopNet / Crexi, Zillow and Redfin are licensed or
partner-only (see services/connections/demo.py) and are never scraped. Connecting one records the choice for
that broker and shows one made-up message from it, always labelled SIMULATED. No outside service is called.
This is separate from the app-wide market research switches on the analyst's Connections page.
"""

import db
from services import connections, permissions
from services.permissions import BROKER

# app ID -> (what it would bring, a made-up message)
APPS = {
    "demo_linkedin": ("Direct messages from your LinkedIn contacts.",
                      "Made-up message: Casey Placeholder asks if you have any small-bay space coming up."),
    "demo_costar": ("Alerts about the listings you follow.",
                    "Made-up alert: a saved search has one new result to look at."),
    "demo_loopnet_crexi": ("Enquiries about your listings.",
                           "Made-up enquiry: Robin Example would like a tour of one of your listings."),
    "demo_zillow": ("Enquiries sent to you through Zillow.",
                    "Made-up enquiry: Sam Placeholder has a question about a neighbourhood."),
    "demo_redfin": ("Enquiries sent to you through Redfin.",
                    "Made-up enquiry: Drew Example asks who the right person to speak to is."),
}


def available():
    """[(adapter, what it would bring)] for every app a broker can connect."""
    return [(connections.by_id(app_id), provides) for app_id, (provides, _) in APPS.items()]


@permissions.allowed(BROKER)
def connected(employee_id=None, db_path=None):
    """{app ID: when it was connected, UTC} for the signed-in broker. employee_id is only used outside the app."""
    actor = permissions.current()
    conn = db.get_connection(db_path)
    try:
        return {row["app_id"]: row["connected_at"] for row in conn.execute(
            "SELECT * FROM broker_apps WHERE employee_id = ?", (actor.id if actor else employee_id,))
            if row["app_id"] in APPS}
    finally:
        conn.close()


@permissions.allowed(BROKER)
def set_connected(app_id, on, employee_id=None, db_path=None):
    """Connect or disconnect one app for the signed-in broker."""
    if app_id not in APPS:
        raise ValueError("That app cannot be connected.")
    actor = permissions.current()
    me = actor.id if actor else employee_id
    db.init_db(db_path)
    conn = db.get_connection(db_path)
    try:
        with conn:
            if on:
                conn.execute("INSERT OR IGNORE INTO broker_apps (employee_id, app_id) VALUES (?, ?)", (me, app_id))
            else:
                conn.execute("DELETE FROM broker_apps WHERE employee_id = ? AND app_id = ?", (me, app_id))
    finally:
        conn.close()


def messages(connected_apps):
    """The simulated message from each connected app, for the feed."""
    return [{"app_id": app_id, "app": connections.by_id(app_id).name, "text": APPS[app_id][1], "received_at": when}
            for app_id, when in connected_apps.items()]
