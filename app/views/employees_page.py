"""Employees (Administrator): the CBRE employee directory, with search and filters, and each person's access.

People and access only: nothing here reads a deal. Every change is saved in the access log.
"""

from html import escape

import streamlit as st

from app import nav, style
from services import employees, metrics
from services.permissions import ANALYST, BROKER, ROLES

DIALOG = "manage_employee"
PEOPLE_ONLY = ("You manage people and access here. Administrators cannot see deals, documents, financials or OMs.")


def people_only_note():
    style.html(f'<div class="people-only">{escape(PEOPLE_ONLY)}</div>')


def works_for_html(person):
    """The broker's name with their Broker ID under it, 'Themselves', or ''."""
    if not person["works_for_broker_id"]:
        return ""
    if person["works_for_broker_id"] == person["id"]:
        return "Themselves"
    return f"{escape(person['works_for_name'])}<small>{escape(person['works_for_code'])}</small>"


def _manage(employee_id):
    nav.open_dialog(DIALOG)
    st.session_state.manage_employee_id = employee_id
    st.session_state.manage_round = st.session_state.get("manage_round", 0) + 1  # fresh fields for this person
    st.session_state.pop("manage_message", None)


def _cell(label, value, kind=""):
    """One value. The label shows only on phones, where the columns stack into a card."""
    return (f'<div class="emp-cell {kind}"><span class="emp-label">{label}</span>'
            f'<span class="emp-value">{value or "–"}</span></div>')


def _row(person):
    roles = "".join(f'<span class="emp-role {role.lower()}">{role}</span>' for role in employees.roles_of(person))
    status = style.pill(person["status"], "approved" if person["status"] == employees.ACTIVE else "other")
    with st.container(key=f"emp_row_{person['id']}", horizontal=True, vertical_alignment="center"):
        style.html('<div class="emp-grid">'
                   f'<div class="emp-who"><b>{escape(person["name"])}</b><span>{escape(person["email"])}</span></div>'
                   + _cell("Role", roles) + _cell("Office", escape(person["office"] or ""))
                   + _cell("Broker ID", escape(person["broker_id"] or "") if person["is_broker"] else "", "mono")
                   + _cell("Works for", works_for_html(person)) + _cell("Status", status) + '</div>')
        st.button("Manage", key=f"emp_manage_{person['id']}", on_click=_manage, args=(person["id"],),
                  help=f"Change {person['name']}'s access")


def _result(action, done):
    """Make one change, then show what happened inside the dialog (also when it was not allowed)."""
    try:
        outcome = action()
    except ValueError as error:
        st.session_state.manage_message = ("error", str(error))
    else:
        st.session_state.manage_message = ("success", done(outcome))
        st.session_state.manage_round += 1


def _save_access(person, round_):
    """Reads the fields at the click itself, so a choice made just before clicking is never missed."""
    choice = st.session_state[f"manage_role_{round_}"]
    roles = employees.ROLE_CHOICES[choice]
    works_for = st.session_state.get(f"manage_works_for_{round_}_{choice}") if ANALYST in roles else None
    works_for = person["id"] if works_for == SELF else works_for
    _result(lambda: employees.set_access(person["id"], roles, works_for),
            lambda changes: f"Saved. {'; '.join(changes)}." if changes else "Nothing changed.")


def _set_status(person, status):
    _result(lambda: employees.set_status(person["id"], status),
            lambda _: "Account disabled. They are signed out at their next click." if status == employees.DISABLED
            else "Account re-enabled. They can sign in again.")


def works_for_picker(people, roles, key, person_id=None, current=None):
    """Who an analyst works for: a broker's employee ID, or SELF for someone who is both roles."""
    brokers = {p["id"]: f"{p['name']} ({p['broker_id']})" for p in employees.active_brokers(people, person_id)}
    options = list(brokers)
    if BROKER in roles:
        options.insert(0, SELF)
        brokers[SELF] = "Themselves (their own deals)"
    current = SELF if current is not None and current == person_id else current
    st.selectbox("Works for", options, index=options.index(current) if current in options else None,
                        format_func=brokers.get, key=key, placeholder="Choose a broker",
                        help="An analyst sees only the deals that belong to this broker.")


SELF = "self"


@st.dialog("Manage access", width="medium", on_dismiss=nav.close_dialog)
def _dialog():
    people = employees.directory()
    person = next((p for p in people if p["id"] == st.session_state.get("manage_employee_id")), None)
    if person is None:
        st.warning("That employee could not be found.")
        return
    code = f" · Broker ID {person['broker_id']}" if person["is_broker"] else ""
    style.html(f'<div class="manage-who"><b>{escape(person["name"])}</b> '
               f'{style.pill(person["status"], "approved" if person["status"] == employees.ACTIVE else "other")}'
               f'<span>{escape(person["email"])} · {escape(person["office"] or "No office")}{escape(code)}</span></div>')
    message = st.session_state.pop("manage_message", None)
    if message:
        getattr(st, message[0])(message[1])
    if person["id"] == st.session_state.user["id"]:
        st.info("This is your own account. Another Administrator has to change it.")
    else:
        _access_form(person, people)
    _history(person["id"])


def _access_form(person, people):
    round_ = st.session_state.manage_round
    names = list(employees.ROLE_CHOICES)
    choice = st.selectbox("Role", names, index=names.index(employees.choice_for(person)), key=f"manage_role_{round_}")
    roles = employees.ROLE_CHOICES[choice]
    if ANALYST in roles:
        works_for_picker(people, roles, f"manage_works_for_{round_}_{choice}", person["id"], person["works_for_broker_id"])
    with st.container(horizontal=True, horizontal_alignment="distribute", key="manage_buttons"):
        st.button("Save access", key="manage_save", type="primary", on_click=_save_access, args=(person, round_))
        if person["status"] == employees.ACTIVE:
            st.button("Disable account", key="manage_disable", icon=":material/block:", on_click=_set_status,
                      args=(person, employees.DISABLED))
        else:
            st.button("Re-enable account", key="manage_enable", icon=":material/check_circle:", on_click=_set_status,
                      args=(person, employees.ACTIVE))
    analysts = [p["name"] for p in people if p["works_for_broker_id"] == person["id"] and p["id"] != person["id"]]
    if analysts and person["status"] == employees.ACTIVE:
        st.caption(f"{', '.join(analysts)} work{'s' if len(analysts) == 1 else ''} for this broker and cannot sign in "
                   "as an analyst while this account is disabled.")


def _history(employee_id):
    with st.expander("Changes to this account"):
        rows = [row for row in employees.log_rows(employee_id) if row["action"] not in employees.SIGN_IN_ACTIONS]
        if not rows:
            st.caption("No changes recorded.")
        for row in rows:
            st.markdown(f"**{row['action']}** by {row['actor_name']}, {metrics.time_ago(row['created_at']) or row['created_at']}"
                        + (f"  \n{row['detail']}" if row["detail"] else ""))


def render():
    with st.container(key="page_head", horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
        st.header("CBRE Employee Directory", width="content")
        st.button("Add employee", key="emp_add", type="primary", icon=":material/person_add:", on_click=nav.open_page,
                  args=("add_employee",))
    people_only_note()
    people = employees.directory()
    with st.container(key="emp_filters"):
        search, role, office, status = st.columns([2.2, 1, 1, 1])
        words = search.text_input("Search", key="emp_search", placeholder="Name, email, office or Broker ID")
        chosen_role = role.selectbox("Role", ROLES, index=None, key="emp_role", placeholder="All roles")
        offices = sorted({p["office"] for p in people if p["office"]})
        chosen_office = office.selectbox("Office", offices, index=None, key="emp_office", placeholder="All offices")
        chosen_status = status.selectbox("Status", (employees.ACTIVE, employees.DISABLED), index=None, key="emp_status",
                                         placeholder="Any status")
    shown = employees.filter_people(people, words, chosen_role, chosen_office, chosen_status)
    style.html(f'<div class="emp-count">Showing {len(shown)} of {len(people)} employees. '
               'Sample data: every person here is fictional.</div>')
    if not shown:
        st.info("Nobody matches. Try a different search or clear a filter.")
    else:
        with st.container(key="emp_table"):
            style.html('<div class="emp-grid emp-head"><div>Name</div><div>Role</div><div>Office</div><div>Broker ID</div>'
                       '<div>Works for</div><div>Status</div></div>')
            for person in shown:
                _row(person)
    if nav.dialog_is_open(DIALOG):
        _dialog()
