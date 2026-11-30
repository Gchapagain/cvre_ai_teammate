"""The people who can sign in: prototype sign-in, and the Administrator's changes to accounts.

Prototype only, not real security: no password is asked for or stored. Every change to an account is a row in
access_log with who made it and when. Nothing here reads or returns deal content: the only thing it ever asks
about deals is whether a broker still has some, so they are never left with nobody who can open them.
"""

import re

import db
from services import permissions
from services.permissions import ADMIN, ANALYST, BROKER

OFFICES = ("Atlanta", "Austin", "Chicago", "Dallas", "Denver", "Fort Worth", "Houston", "New York", "Phoenix")
ACTIVE, DISABLED = "Active", "Disabled"
# What the Administrator can give a person. An Administrator has no other role (see db.py).
ROLE_CHOICES = {"Broker": (BROKER,), "Analyst": (ANALYST,), "Broker and Analyst": (BROKER, ANALYST),
                "Administrator": (ADMIN,)}
NAME_MAX = 80
PAIR_ERROR = ("That Broker ID and email do not match an active analyst. Check the Broker ID with the broker you work "
              "for, and use your own email.")
DISABLED_ERROR = "This account is disabled. Ask an Administrator to turn it back on."
SIGN_IN_ACTIONS = ("Signed in", "Sign-in refused")


class SignInError(ValueError):
    """Why someone could not sign in, in plain words."""


def _connect(db_path):
    db.init_db(db_path)
    return db.get_connection(db_path)


def _by_id(conn, employee_id):
    return conn.execute("SELECT * FROM employees WHERE id = ?", (employee_id,)).fetchone()


def roles_of(person):
    """The roles on a person's account, whether or not they can use them right now."""
    return tuple(role for role in permissions.ROLES if person[permissions.FLAGS[role]])


def choice_for(person):
    """The ROLE_CHOICES name for a person's roles, for example 'Broker and Analyst'."""
    roles = roles_of(person)
    return next(name for name, choice in ROLE_CHOICES.items() if set(choice) == set(roles))


def _log(conn, actor_id, actor_name, action, person, detail=None):
    conn.execute("INSERT INTO access_log (actor_id, actor_name, action, employee_id, employee_name, detail) "
                 "VALUES (?, ?, ?, ?, ?, ?)", (actor_id, actor_name, action, person["id"], person["name"], detail))


def _log_change(conn, action, person, detail=None, by=None):
    """One account change, by the signed-in Administrator (or by name, outside the app)."""
    actor = permissions.current()
    _log(conn, actor.id if actor else None, actor.name if actor else by or "Setup", action, person, detail)


# ---------- signing in ----------

def _check_sign_in(conn, role, person, broker_id):
    """Raises SignInError unless this person can sign in with this role (and, for an analyst, this Broker ID)."""
    if role == ANALYST:
        boss = conn.execute("SELECT * FROM employees WHERE broker_id = ? COLLATE NOCASE", (broker_id,)).fetchone()
        if person is None or boss is None or not person["is_analyst"] or person["works_for_broker_id"] != boss["id"]:
            raise SignInError(PAIR_ERROR)
    elif person is None or not person[permissions.FLAGS[role]]:
        raise SignInError(f"No {role} account uses that email. Check the email, or choose another role above.")
    if person["status"] != ACTIVE:
        raise SignInError(DISABLED_ERROR)
    if role not in permissions.usable_roles(conn, person):
        raise SignInError("The broker you work for no longer has an active account. Ask an Administrator to assign you "
                          "to another broker.")


def sign_in(role, email, broker_id="", db_path=None):
    """Check a prototype sign-in and log it. Returns the session's user, or raises SignInError.

    A refused sign-in is logged only when the email is a real account, so nothing else a person types is saved.
    """
    if role not in permissions.ROLES:
        raise SignInError("Choose Administrator, Broker or Analyst first.")
    email, broker_id = (email or "").strip(), (broker_id or "").strip()
    if not email:
        raise SignInError("Enter your email.")
    if role == ANALYST and not broker_id:
        raise SignInError("Enter the Broker ID of the broker you work for, for example BRK-1001.")
    conn = _connect(db_path)
    try:
        person = conn.execute("SELECT * FROM employees WHERE email = ?", (email,)).fetchone()
        refused = None
        with conn:
            try:
                _check_sign_in(conn, role, person, broker_id)
            except SignInError as error:
                refused = error
            if person is not None:
                _log(conn, person["id"], person["name"], "Sign-in refused" if refused else "Signed in", person,
                     f"As {role}" + (f": {refused}" if refused else ""))
        if refused:
            raise refused
        return session_user(person["id"], role, db_path)
    finally:
        conn.close()


def session_user(employee_id, role, db_path=None):
    """The signed-in user kept in the session, read fresh from the database, or None if the account no longer works.

    If the person lost the role they were using but still has another, they are moved to that one.
    """
    conn = db.get_connection(db_path)
    try:
        person = _by_id(conn, employee_id)
        roles = permissions.usable_roles(conn, person)
        if not roles:
            return None
        role = role if role in roles else roles[0]
        owner_id = {BROKER: person["id"], ANALYST: person["works_for_broker_id"]}.get(role)
        owner = _by_id(conn, owner_id) if owner_id else None
        return {"id": person["id"], "email": person["email"], "full_name": person["name"], "role": role, "roles": roles,
                "owner_id": owner_id, "owner_name": owner["name"] if owner else None}
    finally:
        conn.close()


def samples(role, db_path=None):
    """The seeded sample people for a role, for the sign-in page: [(name, email, Broker ID or '')]."""
    emails = {ADMIN: ("morgan.admin@example.com",), BROKER: ("demo.broker@example.com", "jules.dual@example.com"),
              ANALYST: ("riley.analyst@example.com", "jules.dual@example.com")}[role]
    conn = db.get_connection(db_path)
    try:
        found = []
        for email in emails:
            person = conn.execute("SELECT * FROM employees WHERE email = ?", (email,)).fetchone()
            if role in permissions.usable_roles(conn, person):
                boss = _by_id(conn, person["works_for_broker_id"]) if role == ANALYST else None
                found.append((person["name"], email, boss["broker_id"] if boss else ""))
        return found
    finally:
        conn.close()


def anyone_with(role, db_path=None):
    """True when at least one active account has the role (a database from before roles has no Administrator)."""
    conn = db.get_connection(db_path)
    try:
        return conn.execute(f"SELECT 1 FROM employees WHERE status = 'Active' AND {permissions.FLAGS[role]} = 1"
                            ).fetchone() is not None
    finally:
        conn.close()


@permissions.allowed(BROKER, ANALYST)
def analysts_of(employee_id, db_path=None):
    """The names of the active analysts who work for a broker, not counting the broker themselves."""
    conn = db.get_connection(db_path)
    try:
        return [row["name"] for row in conn.execute(
            "SELECT name FROM employees WHERE works_for_broker_id = ? AND id != ? AND is_analyst = 1 "
            "AND status = 'Active' ORDER BY name", (employee_id, employee_id))]
    finally:
        conn.close()


# ---------- the directory (Administrator) ----------

@permissions.allowed(ADMIN)
def directory(db_path=None):
    """Every employee, by name, with the broker each analyst works for. People only, no deal content."""
    conn = db.get_connection(db_path)
    try:
        return [dict(row) for row in conn.execute(
            """SELECT e.*, b.name AS works_for_name, b.broker_id AS works_for_code
               FROM employees e LEFT JOIN employees b ON b.id = e.works_for_broker_id
               ORDER BY e.name COLLATE NOCASE, e.id""")]
    finally:
        conn.close()


def filter_people(people, search="", role=None, office=None, status=None):
    """The people who match a search (name, email, office or Broker ID, including their broker's) and the filters."""
    words = (search or "").lower().split()

    def matches(person):
        text = " ".join(str(person[key] or "") for key in
                        ("name", "email", "office", "broker_id", "works_for_name", "works_for_code")).lower()
        return (all(word in text for word in words)
                and (not role or bool(person[permissions.FLAGS[role]]))
                and (not office or person["office"] == office)
                and (not status or person["status"] == status))
    return [person for person in people if matches(person)]


def active_brokers(people, besides=None):
    """Who an analyst can be assigned to: active brokers, leaving out one person's own entry."""
    return [p for p in people if p["is_broker"] and p["status"] == ACTIVE and p["id"] != besides]


@permissions.allowed(ADMIN)
def log_rows(employee_id=None, limit=300, db_path=None):
    """The access log, newest first, for everyone or about one person."""
    conn = db.get_connection(db_path)
    try:
        where = "WHERE employee_id = ?" if employee_id else ""
        return [dict(row) for row in conn.execute(
            f"SELECT * FROM access_log {where} ORDER BY id DESC LIMIT ?", ((employee_id,) if employee_id else ()) + (limit,))]
    finally:
        conn.close()


# ---------- changes to accounts (Administrator) ----------

def _clean_roles(roles):
    if set(roles) not in [set(choice) for choice in ROLE_CHOICES.values()]:
        raise ValueError("Choose Broker, Analyst, Broker and Analyst, or Administrator. An Administrator has no other "
                         "role, so they never see deal content.")
    return tuple(roles)


def _check_broker(conn, broker_id, person_id, roles):
    """The broker an analyst is given must be active. Someone who is both can work for themselves."""
    if broker_id is None:
        raise ValueError("Choose the broker this analyst works for.")
    if broker_id == person_id:
        if BROKER not in roles:
            raise ValueError("Only someone who is also a broker can work for themselves.")
        return
    broker = _by_id(conn, broker_id)
    if broker is None or not broker["is_broker"] or broker["status"] != ACTIVE:
        raise ValueError("Choose an active broker for this analyst.")


def _not_yourself(employee_id):
    actor = permissions.current()
    if actor is not None and actor.id == employee_id:
        raise ValueError("You cannot change your own account. Ask another Administrator.")


def _existing(conn, employee_id):
    person = _by_id(conn, employee_id)
    if person is None:
        raise ValueError("That employee could not be found.")
    return person


@permissions.allowed(ADMIN)
def add(name, email, roles, office, works_for=None, own_analyst=False, title=None, phone=None, by=None, db_path=None):
    """Create an account and return its row as a dict. Brokers get the next Broker ID.

    works_for: the employee ID of the broker an analyst works for. own_analyst=True means themselves, for
    someone who is both. by: who to log outside the app (in the app it is always the signed-in Administrator).
    """
    name, email = " ".join((name or "").split()), (email or "").strip().lower()
    if not name or len(name) > NAME_MAX:
        raise ValueError(f"Enter a name of up to {NAME_MAX} characters.")
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        raise ValueError("Enter a full email address, for example name@example.com.")
    if not office:
        raise ValueError("Choose an office.")
    roles = _clean_roles(roles)
    actor = permissions.current()
    conn = _connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")  # so two accounts made at the same moment never get the same Broker ID
        with conn:
            if conn.execute("SELECT 1 FROM employees WHERE email = ?", (email,)).fetchone():
                raise ValueError("Someone in the directory already uses that email.")
            if ANALYST in roles and not (own_analyst and BROKER in roles):
                _check_broker(conn, works_for, None, roles)
            new_id = conn.execute(
                "INSERT INTO employees (name, email, is_admin, is_broker, is_analyst, broker_id, office, title, phone, "
                "created_by) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (name, email, int(ADMIN in roles), int(BROKER in roles), int(ANALYST in roles),
                 db.next_broker_id(conn) if BROKER in roles else None, office, title, phone,
                 actor.name if actor else by or "Setup")).lastrowid
            if ANALYST in roles:
                conn.execute("UPDATE employees SET works_for_broker_id = ? WHERE id = ?",
                             (new_id if own_analyst and BROKER in roles else works_for, new_id))
            person = _by_id(conn, new_id)
            _log_change(conn, "Account created", person, _summary(conn, person), by)
            return dict(person)
    finally:
        conn.close()


def _summary(conn, person):
    parts = [choice_for(person), person["office"]]
    if person["is_broker"]:
        parts.append(f"Broker ID {person['broker_id']}")
    if person["works_for_broker_id"]:
        parts.append(f"works for {_broker_name(conn, person)}")
    return " · ".join(part for part in parts if part)


def _broker_name(conn, person):
    if person["works_for_broker_id"] is None:
        return "nobody"
    return "themselves" if person["works_for_broker_id"] == person["id"] else _by_id(conn, person["works_for_broker_id"])["name"]


@permissions.allowed(ADMIN)
def set_status(employee_id, status, by=None, db_path=None):
    """Disable an account or turn it back on. Takes effect at the person's next click. Returns True if it changed."""
    if status not in (ACTIVE, DISABLED):
        raise ValueError("The status must be Active or Disabled.")
    _not_yourself(employee_id)
    conn = _connect(db_path)
    try:
        with conn:
            person = _existing(conn, employee_id)
            if person["status"] == status:
                return False
            conn.execute("UPDATE employees SET status = ? WHERE id = ?", (status, employee_id))
            _log_change(conn, "Account disabled" if status == DISABLED else "Account re-enabled", person,
                        f"{person['status']} → {status}", by)
            return True
    finally:
        conn.close()


@permissions.allowed(ADMIN)
def set_access(employee_id, roles, works_for=None, by=None, db_path=None):
    """Change a person's roles and, for an analyst, the broker they work for. Returns what changed, in words.

    The Broker role cannot be taken away while other analysts work for the person or deals belong to them:
    otherwise those analysts could not sign in and nobody could open those deals.
    """
    roles = _clean_roles(roles)
    _not_yourself(employee_id)
    conn = _connect(db_path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        with conn:
            person = _existing(conn, employee_id)
            before, boss_before = choice_for(person), _broker_name(conn, person)
            if person["is_broker"] and BROKER not in roles:
                _check_can_stop_being_broker(conn, employee_id)
            if ANALYST not in roles:
                works_for = None
            elif works_for != person["works_for_broker_id"] or works_for is None or works_for == employee_id:
                _check_broker(conn, works_for, employee_id, roles)  # a broker they already have may be disabled
            conn.execute("UPDATE employees SET is_admin = ?, is_broker = ?, is_analyst = ?, broker_id = ?, "
                         "works_for_broker_id = ? WHERE id = ?",
                         (int(ADMIN in roles), int(BROKER in roles), int(ANALYST in roles),
                          person["broker_id"] or (db.next_broker_id(conn) if BROKER in roles else None),
                          works_for, employee_id))
            person = _by_id(conn, employee_id)
            after, boss_after = choice_for(person), _broker_name(conn, person)
            changes = []
            if after != before:
                changes.append(f"Role: {before} → {after}")
                _log_change(conn, "Role changed", person, f"{before} → {after}", by)
            if boss_after != boss_before:
                changes.append(f"Works for: {boss_before} → {boss_after}")
                _log_change(conn, "Analyst reassigned", person, f"{boss_before} → {boss_after}", by)
            return changes
    finally:
        conn.close()


def _check_can_stop_being_broker(conn, employee_id):
    analysts = [row["name"] for row in conn.execute(
        "SELECT name FROM employees WHERE works_for_broker_id = ? AND id != ? ORDER BY name", (employee_id, employee_id))]
    if analysts:
        raise ValueError(f"First reassign the analysts who work for this broker: {', '.join(analysts)}.")
    if conn.execute("SELECT 1 FROM deals WHERE owner_id = ?", (employee_id,)).fetchone():
        raise ValueError("Deals still belong to this broker, so they need to stay a broker.")
