"""Add employee (Administrator): create an account. The app makes a broker's Broker ID."""

import streamlit as st

from app import nav
from app.views.employees_page import SELF, people_only_note, works_for_picker
from services import employees
from services.permissions import ANALYST, BROKER


def _create(round_):
    """Runs on the button click and reads the fields then: save, then empty the form. If something is wrong, keep what was typed."""
    roles = employees.ROLE_CHOICES.get(st.session_state[f"add_role_{round_}"], ())
    works_for = st.session_state.get(f"add_works_for_{round_}")
    try:
        person = employees.add(st.session_state[f"add_name_{round_}"], st.session_state[f"add_email_{round_}"], roles,
                               st.session_state[f"add_office_{round_}"], None if works_for == SELF else works_for,
                               own_analyst=works_for == SELF)
    except ValueError as error:
        st.session_state.add_message = ("error", str(error))
        return
    code = f" Broker ID: **{person['broker_id']}**." if person["broker_id"] else ""
    st.session_state.add_message = ("success", f"Account created for {person['name']}.{code} They can sign in now.")
    st.session_state.add_round = round_ + 1


def render():
    st.header("Add employee")
    people_only_note()
    message = st.session_state.pop("add_message", None)
    if message:
        getattr(st, message[0])(message[1])
    people = employees.directory()
    round_ = st.session_state.get("add_round", 0)
    with st.container(border=True, key="add_employee_card"):
        left, right = st.columns(2)
        left.text_input("Name", key=f"add_name_{round_}", max_chars=employees.NAME_MAX)
        right.text_input("Email", key=f"add_email_{round_}", placeholder="name@example.com")
        left, right = st.columns(2)
        choice = left.selectbox("Role", list(employees.ROLE_CHOICES), index=None, key=f"add_role_{round_}",
                                placeholder="Choose a role")
        right.selectbox("Office", employees.OFFICES, index=None, key=f"add_office_{round_}", placeholder="Choose an office")
        roles = employees.ROLE_CHOICES.get(choice, ())
        if BROKER in roles:
            st.caption("The Broker ID is made for you when you create the account.")
        if ANALYST in roles:
            works_for_picker(people, roles, f"add_works_for_{round_}")
        st.button("Create account", key="add_create", type="primary", icon=":material/person_add:", on_click=_create,
                  args=(round_,), disabled=not roles)
        st.caption("Prototype: no password is created and no email is sent. Use fictional people only.")
    st.button("Back to Employees", key="add_back", type="tertiary", icon=":material/arrow_back:", on_click=nav.open_page,
              args=("employees",))
