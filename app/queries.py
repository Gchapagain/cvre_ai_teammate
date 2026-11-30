"""Every database read the screens need. The app only reads: it opens the database read-only.

Every list is limited to the deals of the broker the signed-in person works with (MINE), and every read
about one deal is refused unless that deal is theirs (@one_deal). See services/permissions.py.
"""

import functools
import json
import sqlite3

import db
from services import permissions

# SQL for "this row belongs to the signed-in person's broker". :owner is None (no limit) outside the app.
MINE = "(:owner IS NULL OR {}owner_id = :owner)"


def _mine(table=""):
    return MINE.format(f"{table}." if table else "")


def _owner():
    return {"owner": permissions.scope()}


def one_deal(read):
    """Refuse a read about a deal that does not belong to the signed-in person's broker."""
    @functools.wraps(read)
    def wrapper(deal_id, *args, **kwargs):
        if not permissions.can_see(deal_id):
            raise permissions.Denied(permissions.NOT_YOURS)
        return read(deal_id, *args, **kwargs)
    return wrapper


def database_ready():
    """True when the database file exists and holds sample deals. Never creates the file."""
    if not db.DB_PATH.exists():
        return False
    try:
        return _one("SELECT COUNT(*) AS n FROM deals")["n"] > 0
    except sqlite3.Error:
        return False


def _connect():
    conn = sqlite3.connect(f"file:{db.DB_PATH}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _all(sql, params=()):
    conn = _connect()
    try:
        return [dict(row) for row in conn.execute(sql, params)]
    finally:
        conn.close()


def _one(sql, params=()):
    rows = _all(sql, params)
    return rows[0] if rows else None


def dashboard_stats():
    return _one(
        f"""SELECT
             (SELECT COUNT(*) FROM deals WHERE status != 'Approved' AND {_mine()})     AS active_deals,
             (SELECT COUNT(*) FROM deals WHERE status = 'Needs Review' AND {_mine()})  AS needs_review,
             (SELECT COUNT(*) FROM flags f JOIN deals d ON d.id = f.deal_id
               WHERE f.status = 'open' AND {_mine("d")})                               AS anomalies""", _owner()
    )


def needs_attention(deal):
    """A deal a person should look at first: it is waiting for review or has an anomaly."""
    return deal["status"] == "Needs Review" or deal["flag_count"] > 0


def list_deals():
    """Every deal, the ones needing attention first, approved ones last."""
    return _all(
        f"""SELECT d.id, d.name, d.property_type, d.submarket, d.status,
                  (SELECT COUNT(*) FROM rent_roll_units u WHERE u.deal_id = d.id) AS unit_count,
                  (SELECT COUNT(*) FROM flags f WHERE f.deal_id = d.id AND f.status = 'open') AS flag_count
           FROM deals d WHERE {_mine("d")}
           ORDER BY CASE WHEN flag_count > 0 OR d.status = 'Needs Review' THEN 0
                         WHEN d.status = 'Approved' THEN 2 ELSE 1 END, d.id""", _owner()
    )


def get_deal(deal_id):
    """The deal, or None if there is no such deal among the ones the signed-in person can see."""
    return _one(f"SELECT * FROM deals WHERE id = :id AND {_mine()}", {"id": deal_id, **_owner()})


@one_deal
def deal_units(deal_id):
    return _all("SELECT * FROM rent_roll_units WHERE deal_id = ? ORDER BY id", (deal_id,))


@one_deal
def deal_flags(deal_id):
    return _all("SELECT * FROM flags WHERE deal_id = ? ORDER BY id", (deal_id,))


@one_deal
def deal_t12(deal_id):
    return _all(
        "SELECT category, line_item, period, amount FROM t12_line_items WHERE deal_id = ? ORDER BY id", (deal_id,)
    )


@one_deal
def deal_t12_with_documents(deal_id):
    return _all("SELECT document_id, category, line_item FROM t12_line_items WHERE deal_id = ?", (deal_id,))


@one_deal
def latest_draft(deal_id):
    """The newest draft narrative, or None. A database from before drafts were reshaped has none."""
    try:
        return _one("SELECT id, deal_id, text, status, edited, created_at FROM drafts WHERE deal_id = ? "
                    "ORDER BY id DESC LIMIT 1", (deal_id,))
    except sqlite3.OperationalError:
        return None


@one_deal
def deal_notes(deal_id):
    """Notes on a deal, oldest first. A database from before notes existed simply has none."""
    try:
        return _all("SELECT id, text, source, created_at FROM deal_notes WHERE deal_id = ? ORDER BY id", (deal_id,))
    except sqlite3.OperationalError:
        return []


@one_deal
def deal_findings(deal_id):
    """Saved research findings with their sources decoded. A database from before research has none."""
    try:
        rows = _all("SELECT * FROM research_findings WHERE deal_id = ? ORDER BY id", (deal_id,))
    except sqlite3.OperationalError:
        return []
    for row in rows:
        row["sources"] = json.loads(row["sources"])
    return rows


@one_deal
def deal_recommendations(deal_id):
    """Saved recommendations (rule decisions and AI suggestions) with evidence decoded."""
    try:
        rows = _all("SELECT * FROM recommendations WHERE deal_id = ? ORDER BY id", (deal_id,))
    except sqlite3.OperationalError:
        return []
    for row in rows:
        row["evidence"] = json.loads(row["evidence"])
    return rows


@one_deal
def deal_edits(deal_id):
    try:
        return _all("SELECT * FROM edits WHERE deal_id = ? ORDER BY id", (deal_id,))
    except sqlite3.OperationalError:
        return []


@one_deal
def deal_events(deal_id):
    """The activity timeline, newest first."""
    try:
        return _all("SELECT * FROM deal_events WHERE deal_id = ? ORDER BY id DESC", (deal_id,))
    except sqlite3.OperationalError:
        return []


@one_deal
def deal_documents(deal_id):
    return _all("SELECT * FROM documents WHERE deal_id = ? ORDER BY id", (deal_id,))


def schema_version():
    """The schema version recorded in the database (0 for one made before versions were recorded)."""
    conn = _connect()
    try:
        return conn.execute("PRAGMA user_version").fetchone()[0]
    finally:
        conn.close()


def projects(deal_id=None):
    """Every deal (or just one) for the Home project strip and a broker's deal header, with the counts its progress is calculated from.

    Needing attention first and approved last, like the deals list. Research counts only real
    findings: simulated ones can never be accepted, so they never count as reviewed or waiting.
    """
    return _all(
        f"""SELECT d.id, d.name, d.property_type, d.submarket, d.status, d.photo_path,
                  (SELECT COUNT(*) FROM documents x WHERE x.deal_id = d.id) AS documents,
                  (SELECT COUNT(*) FROM documents x WHERE x.deal_id = d.id AND x.status = 'Read') AS documents_read,
                  (SELECT COUNT(*) FROM flags x WHERE x.deal_id = d.id) AS flags,
                  (SELECT COUNT(*) FROM rent_roll_units x WHERE x.deal_id = d.id) AS units,
                  (SELECT COUNT(*) FROM flags x WHERE x.deal_id = d.id AND x.status = 'open') AS open_flags,
                  (SELECT COUNT(*) FROM drafts x WHERE x.deal_id = d.id) AS drafts,
                  (SELECT COUNT(*) FROM research_findings x
                    WHERE x.deal_id = d.id AND x.simulated = 0 AND x.status = 'new') AS findings_new,
                  (SELECT COUNT(*) FROM research_findings x
                    WHERE x.deal_id = d.id AND x.simulated = 0 AND x.status != 'new') AS findings_reviewed
           FROM deals d WHERE {_mine("d")} AND (:id IS NULL OR d.id = :id)
           ORDER BY CASE WHEN open_flags > 0 OR d.status = 'Needs Review' THEN 0
                         WHEN d.status = 'Approved' THEN 2 ELSE 1 END, d.id""", {"id": deal_id, **_owner()}
    )


def open_flag_count():
    return _one(f"SELECT COUNT(*) AS n FROM flags f JOIN deals d ON d.id = f.deal_id "
                f"WHERE f.status = 'open' AND {_mine('d')}", _owner())["n"]


def feed_rows():
    """Everything the Home feed is built from, read fresh each time (services/feed.py turns it into items)."""
    mine, owner = _mine("d"), _owner()
    rows = {
        "flags": _all(f"""SELECT f.id, f.deal_id, d.name AS deal_name, f.unit_number, f.rule, f.field, f.actual_value,
                                f.threshold, f.message, f.created_at
                         FROM flags f JOIN deals d ON d.id = f.deal_id
                         WHERE f.status = 'open' AND {mine} ORDER BY f.id""", owner),
        "review_deals": _all(f"SELECT d.id AS deal_id, d.name AS deal_name, d.updated_at FROM deals d "
                             f"WHERE d.status = 'Needs Review' AND {mine} ORDER BY d.id", owner),
        "documents": _all(f"""SELECT x.id, x.deal_id, d.name AS deal_name, x.filename, x.status, x.source, x.received_at
                             FROM documents x JOIN deals d ON d.id = x.deal_id
                             WHERE x.status IN ('Received', 'Needs password') AND {mine} ORDER BY x.id""", owner),
        "drafts": _all(f"""SELECT x.id, x.deal_id, d.name AS deal_name, x.created_at FROM drafts x
                          JOIN deals d ON d.id = x.deal_id
                          WHERE x.status = 'Generated, not sent' AND {mine}
                            AND x.id = (SELECT MAX(y.id) FROM drafts y WHERE y.deal_id = x.deal_id) ORDER BY x.id""", owner),
        "research": _all(f"""SELECT x.deal_id, d.name AS deal_name, COUNT(*) AS waiting, MAX(x.id) AS newest,
                                   MAX(x.fetched_at) AS fetched_at
                            FROM research_findings x JOIN deals d ON d.id = x.deal_id
                            WHERE x.status = 'new' AND x.simulated = 0 AND {mine}
                            GROUP BY x.deal_id ORDER BY x.deal_id""", owner),
        "meetings": meetings(),
        "emails": _all(f"""SELECT e.*, d.name AS deal_name FROM emails e LEFT JOIN deals d ON d.id = e.deal_id
                           WHERE e.status = 'new' AND {_mine("e")} ORDER BY e.received_at DESC, e.id""", owner),
        "state": _feed_state(),
    }
    actor = permissions.current()
    if actor is not None and actor.role == permissions.BROKER:
        from services import broker_apps
        rows["messages"] = broker_apps.messages(broker_apps.connected())
    for email in rows["emails"]:
        email["attachment_names"] = json.loads(email["attachment_names"] or "[]")
    rows["om"] = om_summaries()
    return rows


def meetings():
    """Every meeting of the signed-in person's broker, in time order."""
    return _all(f"""SELECT m.*, d.name AS deal_name FROM meetings m LEFT JOIN deals d ON d.id = m.deal_id
                    WHERE {_mine("m")} ORDER BY m.starts_at, m.id""", _owner())


def _feed_state():
    """What this person did with feed items. Keys from before roles have no person in them and count for everyone."""
    prefix, shared, own = permissions.state_prefix(), {}, {}
    for row in _all("SELECT * FROM notification_state"):
        key = row["item_key"]
        if "|" not in key:
            shared[key] = row
        elif prefix and key.startswith(prefix):
            own[key.removeprefix(prefix)] = row
    return {**shared, **own}


def feed_items(now):
    """(rows, items) for Home and the bell, in the signed-in person's role: a broker gets the shorter feed."""
    from services import feed
    rows = feed_rows()
    items = feed.build(rows, now)
    actor = permissions.current()
    return rows, feed.for_broker(items) if actor is not None and actor.role == permissions.BROKER else items


def om_summaries():
    """Each deal's OM completion for the feed and the rail."""
    from services import om_engine, feed  # here, to keep queries free of service imports at load time
    summaries = []
    for deal in _all(f"SELECT id, name FROM deals WHERE {_mine()} ORDER BY id", _owner()):
        state = om_engine.build(om_facts(deal["id"]))
        summaries.append({"deal_id": deal["id"], "deal_name": deal["name"], "percent": state.percent,
                          "missing": len(state.required_missing()),
                          "waiting": len([s for s in state.waiting() if s.slot.required]),
                          "message": om_engine.summary_line(state, feed.short_name(deal["name"]))})
    return summaries


def deal_choices():
    """(id, name) for every deal, for pickers."""
    return [(row["id"], row["name"]) for row in _all(f"SELECT id, name FROM deals WHERE {_mine()} ORDER BY name", _owner())]


def _om_table(sql, params):
    """OM rows; a database from before the OM Builder simply has none."""
    try:
        return _all(sql, params)
    except sqlite3.OperationalError:
        return []


def profile(email=None):
    """The broker's profile for the OM contacts page: the broker whose deals the person sees."""
    from services import om_facts as facts
    conn = _connect()
    try:
        return facts.profile(conn, email, permissions.scope())
    finally:
        conn.close()


@one_deal
def om_facts(deal_id, email=None):
    """Everything the OM engine (services/om_engine.py) works from for one deal, read-only."""
    from services import om_facts as facts
    conn = _connect()
    try:
        return facts.load(conn, deal_id, email)
    finally:
        conn.close()


@one_deal
def om_exports(deal_id):
    """Every OM file made for a deal, newest first."""
    return _om_table("SELECT * FROM om_exports WHERE deal_id = ? ORDER BY version DESC, format DESC", (deal_id,))


@one_deal
def om_assets(deal_id):
    """The deal's OM photos (on a slide or not), read-only."""
    return _om_table("SELECT * FROM om_assets WHERE deal_id = ? ORDER BY slot_id, position, id", (deal_id,))


@one_deal
def om_events(deal_id):
    return _om_table("SELECT * FROM om_events WHERE deal_id = ? ORDER BY id", (deal_id,))


@one_deal
def om_questions(deal_id):
    return _om_table("SELECT * FROM om_questions WHERE deal_id = ? ORDER BY id", (deal_id,))


@one_deal
def bov_values(deal_id):
    """Values from a BOV, if any were saved, shown only as a suggestion for the price."""
    return _om_table("SELECT metric, value, unit, created_at FROM valuation_outputs WHERE deal_id = ? "
                     "AND (metric LIKE '%BOV%' OR metric LIKE '%value%') AND value IS NOT NULL ORDER BY id DESC", (deal_id,))
