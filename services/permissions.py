"""Who may do what. Checked on every page and on every action, not only by hiding buttons.

- Administrator: people and access only. Never deal content.
- Analyst: everything in the app, for the deals of the one broker they work for.
- Broker: Home, Memos, Connections, and each of their own deals' OM and Recommendations.

current() reads the signed-in person from the database every time, so disabling an account, changing a role
or moving an analyst works at once, even for someone already signed in.

Reads:  app/queries.py limits every query to scope(), the broker whose deals the person may see.
Writes: every service function a screen calls is marked @allowed(...) with the roles that may use it. It also
        checks that the deal (or the draft, flag, document, ... named in the call) belongs to that broker.

Outside the app (seed.py, tools, tests, and background work a person's allowed click started) there is no
signed-in person and nothing is limited, the same rule as services/ai_limits.py.
"""

import functools
import inspect
from dataclasses import dataclass

import db

ADMIN, BROKER, ANALYST = "Administrator", "Broker", "Analyst"
ROLES = (ADMIN, BROKER, ANALYST)
FLAGS = {ADMIN: "is_admin", BROKER: "is_broker", ANALYST: "is_analyst"}
NOT_SIGNED_IN = "You are not signed in, or your account has changed. Sign in again to go on."
NOT_YOURS = "That could not be found among the deals you can open."


class Denied(ValueError):
    """Not allowed. The message is safe to show. A ValueError, so screens already show it as a plain message."""


@dataclass(frozen=True)
class Actor:
    """The signed-in person, in the role they are viewing as."""
    id: int
    name: str
    email: str
    role: str
    owner_id: int | None  # the broker whose deals they may see; None for an Administrator


# Signed out, disabled, or no longer holding the role: matches no role and no deal.
NOBODY = Actor(0, "", "", "", None)


def usable_roles(conn, person):
    """The roles a person can use now. A disabled person has none. An analyst also needs their broker to be active."""
    if person is None or person["status"] != "Active":
        return []
    roles = [role for role in ROLES if person[FLAGS[role]]]
    if ANALYST in roles and not conn.execute(
            "SELECT 1 FROM employees WHERE id = ? AND is_broker = 1 AND status = 'Active'",
            (person["works_for_broker_id"],)).fetchone():
        roles.remove(ANALYST)
    return roles


def actor_for(employee_id, role, db_path=None):
    """The Actor for a person in one role, or NOBODY if they may not use that role now."""
    conn = db.get_connection(db_path)
    try:
        person = conn.execute("SELECT * FROM employees WHERE id = ?", (employee_id,)).fetchone()
        if role not in usable_roles(conn, person):
            return NOBODY
    finally:
        conn.close()
    owner = {BROKER: person["id"], ANALYST: person["works_for_broker_id"]}.get(role)
    return Actor(person["id"], person["name"], person["email"], role, owner)


def current():
    """The signed-in Actor, NOBODY if nobody valid is signed in, or None outside the app."""
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
    except ImportError:
        return None
    if get_script_run_ctx(suppress_warning=True) is None:
        return None
    import streamlit as st
    user = st.session_state.get("user") or {}
    return actor_for(user["id"], user.get("role")) if user.get("id") else NOBODY


def scope():
    """The broker whose deals can be read: None means no limit (outside the app), 0 means none at all."""
    actor = current()
    return None if actor is None else actor.owner_id or 0


def owner_for_new(conn):
    """The broker a new deal, meeting or email belongs to. Outside the app: the first broker."""
    actor = current()
    if actor is not None:
        return actor.owner_id
    return conn.execute("SELECT MIN(id) FROM employees WHERE is_broker = 1").fetchone()[0]


def state_prefix():
    """What a person's read / snoozed / dismissed feed items are stored under, so each person has their own."""
    actor = current()
    return f"{actor.id}|" if actor is not None else ""


def can_see(deal_id, db_path=None):
    """True when the deal belongs to the broker the person can see (always, outside the app)."""
    owner = scope()
    if owner is None:
        return True
    conn = db.get_connection(db_path)
    try:
        return conn.execute("SELECT 1 FROM deals WHERE id = ? AND owner_id = ?", (deal_id, owner)).fetchone() is not None
    finally:
        conn.close()


def check_owner_email(email):
    """A profile or logo can only be changed for the broker whose deals the person sees."""
    actor = current()
    if actor is None:
        return
    conn = db.get_connection()
    try:
        if not conn.execute("SELECT 1 FROM employees WHERE id = ? AND email = ?", (actor.owner_id, email)).fetchone():
            raise Denied("You can only change your own details, or those of the broker you work for.")
    finally:
        conn.close()


def _through_deal(table, column="id"):
    return f"SELECT d.owner_id FROM {table} x JOIN deals d ON d.id = x.deal_id WHERE x.{column} = ?"


# Argument name -> how to find the broker that thing belongs to.
OWNER_OF = {
    "deal_id": "SELECT owner_id FROM deals WHERE id = ?",
    "document_id": _through_deal("documents"),
    "draft_id": _through_deal("drafts"),
    "flag_id": _through_deal("flags"),
    "finding_id": _through_deal("research_findings"),
    "rec_id": _through_deal("recommendations"),
    "batch_id": _through_deal("edits", "batch_id"),
    "change_ids": _through_deal("deal_changes"),
    "meeting_id": "SELECT owner_id FROM meetings WHERE id = ?",
    "email_id": "SELECT owner_id FROM emails WHERE id = ?",
}


def _check_ownership(actor, arguments):
    conn = db.get_connection(arguments.get("db_path"))
    try:
        for name, value in arguments.items():
            if name == "deal" and value:  # run_research is given the deal itself
                name, value = "deal_id", value["id"]
            if name not in OWNER_OF or value is None:
                continue
            for one in value if isinstance(value, (list, tuple, set)) else [value]:
                owners = {row[0] for row in conn.execute(OWNER_OF[name], (one,))}
                if owners != {actor.owner_id}:  # someone else's, or it does not exist
                    raise Denied(NOT_YOURS)
    finally:
        conn.close()


def allowed(*roles):
    """Only these roles may call the function, and only for things that belong to their broker."""
    def decorate(function):
        signature = inspect.signature(function)

        @functools.wraps(function)
        def wrapper(*args, **kwargs):
            actor = current()
            if actor is not None:
                if actor is NOBODY:
                    raise Denied(NOT_SIGNED_IN)
                if actor.role not in roles:
                    raise Denied(f"This is available to {people(roles)}.")
                _check_ownership(actor, signature.bind(*args, **kwargs).arguments)
            return function(*args, **kwargs)

        wrapper.allowed_roles = roles
        return wrapper
    return decorate


def people(roles):
    """'analysts', 'brokers and analysts', for messages."""
    names = {ADMIN: "administrators", BROKER: "brokers", ANALYST: "analysts"}
    return " and ".join(names[role] for role in ROLES if role in roles)
