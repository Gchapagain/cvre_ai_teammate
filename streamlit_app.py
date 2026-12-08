"""CBRE AI Teammate. Start with:  .venv/bin/streamlit run streamlit_app.py

Viewing only reads the database. The app never runs seed.py and never deletes data.
"""

import os
from html import escape

import streamlit as st

from app import fresh


def _use_cloud_secrets():
    """On Streamlit Cloud, settings live in the app's Secrets instead of .env. Copy the plain text ones
    into the environment (never overriding one that is already set), before anything reads them."""
    try:
        secrets = dict(st.secrets)
    except Exception:  # no secrets file: running locally with .env
        return
    for name, value in secrets.items():
        if isinstance(value, str):
            os.environ.setdefault(name, value)


_use_cloud_secrets()
fresh.ensure()  # must run before the imports below: see app/fresh.py

from app import access, nav, queries, style  # noqa: E402
from services import gemini  # noqa: E402
import db  # noqa: E402
from services.permissions import ADMIN, ANALYST, BROKER  # noqa: E402
from app.views import (access_log_page, add_employee, assistant, broker_apps_page, connections_page,  # noqa: E402
                       dashboard, deal, employees_page, home, login, memos_page, new_deal, quick_add, rename,
                       settings)

st.set_page_config(page_title="CBRE AI Teammate", layout="wide")
style.apply()


# Each role's menu: (key, label, what it does).
TOP_NAV = {
    ADMIN: (("nav_employees", "Employees", nav.open_page, ("employees",)),
            ("nav_add_employee", "Add employee", nav.open_page, ("add_employee",)),
            ("nav_access_log", "Access log", nav.open_page, ("access_log",))),
    BROKER: (("nav_home_link", "Home", nav.go_home, ()),
             ("nav_memos", "Memos", nav.open_page, ("memos",)),
             ("nav_connections", "Connections", nav.open_connections, ())),
    ANALYST: (("nav_home_link", "Home", nav.go_home, ()),
              ("nav_all_deals", "All deals", nav.go_all_deals, ()),
              ("nav_connections", "Connections", nav.open_connections, ())),
}


def _top_bar(user):
    """The full-width bar across the top: brand and the role's menu on the left; the person, their role (or the
    role switcher) and sign out on the right. An Administrator gets no deal tools at all."""
    role, works_with_deals = user["role"], user["role"] != ADMIN
    with st.container(key="topbar", horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
        with st.container(key="topbar_nav", horizontal=True, vertical_alignment="center", width="content"):
            st.button("CBRE AI Teammate", key="nav_home", type="tertiary", on_click=nav.go_start)
            for key, label, action, args in TOP_NAV[role]:
                st.button(label, key=key, type="tertiary", on_click=action, args=args)
        with st.container(key="topbar_user", horizontal=True, vertical_alignment="center", width="content"):
            if works_with_deals:
                # Desktop and tablet (phones use the centre of the bottom bar): add a property with just its name.
                st.button("New property", key="nav_add", icon=":material/add:", on_click=quick_add.open_dialog,
                          help="Add a property with just its name")
                unread = home.unread_count()
                st.button(str(unread), key="nav_bell", icon=":material/notifications:", type="tertiary", on_click=nav.go_home,
                          help=f"{unread} unread on Home" if unread else "Nothing unread on Home")
                if gemini.simulated():
                    st.markdown('<span class="pill simulated">SIMULATED AI</span>', unsafe_allow_html=True, width="content")
            switching = access.switcher()
            if works_with_deals:
                st.button(user["full_name"], key="nav_settings", type="tertiary", on_click=nav.open_settings,
                          icon=":material/person:", help=f"{user['full_name']}: Settings (title, phone and logo for the OM)")
            else:
                st.markdown(f'<div class="who admin-name">{escape(user["full_name"])}</div>', unsafe_allow_html=True, width="content")
            if not switching:
                st.markdown(f'<div class="who"><span class="role-badge">{escape(role)}</span></div>',
                            unsafe_allow_html=True, width="content")
            st.button("Sign out", key="sign_out", on_click=access.sign_out)
            # Phones only (CSS hides it elsewhere): name, Settings and Sign out behind one menu button.
            with st.popover("Menu", icon=":material/menu:", key="nav_menu"):
                st.markdown(f'<div class="menu-who"><b>{escape(user["full_name"])}</b>'
                            f'<span class="role-badge">{escape(role)}</span>'
                            f'{style.pill("SIMULATED AI", "simulated") if gemini.simulated() else ""}</div>', unsafe_allow_html=True)
                if works_with_deals:
                    st.button("Settings", key="menu_settings", icon=":material/person:", on_click=nav.open_settings, width="stretch")
                st.button("Sign out", key="menu_sign_out", icon=":material/logout:", on_click=access.sign_out, width="stretch")


HOME_TAB = ("bnav_home", "Home", ":material/home:", nav.go_home, (), ("home",))
SHARED_TABS = (("bnav_add", "New", ":material/add:", quick_add.open_dialog, (), ()),
               ("bnav_connections", "Connections", ":material/hub:", nav.open_connections, (), ("connections",)),
               ("bnav_settings", "Settings", ":material/person:", nav.open_settings, (), ("settings",)))
# Phone bottom bar for each role: (key, label, icon, what it does, its arguments, pages it stands for).
BOTTOM_NAV = {
    ADMIN: (("bnav_employees", "Employees", ":material/groups:", nav.open_page, ("employees",), ("employees",)),
            ("bnav_add_employee", "Add employee", ":material/person_add:", nav.open_page, ("add_employee",), ("add_employee",)),
            ("bnav_access_log", "Access log", ":material/history:", nav.open_page, ("access_log",), ("access_log",))),
    BROKER: (("bnav_home", "Home", ":material/home:", nav.go_home, (), ("home", "deal")),
             ("bnav_memos", "Memos", ":material/edit_note:", nav.open_page, ("memos",), ("memos",)), *SHARED_TABS),
    ANALYST: (HOME_TAB, ("bnav_deals", "Deals", ":material/work:", nav.go_all_deals, (), ("dashboard", "deal")), *SHARED_TABS),
}


def _bottom_nav(role):
    """Phones only (CSS hides it elsewhere): the role's pages pinned to the bottom of the screen, with a raised
    "+ New" in the centre for brokers and analysts.

    A bottom bar is always in view and needs one tap, unlike a menu that has to be opened first."""
    page = st.session_state.get("page")
    with st.container(key="bottom_nav", horizontal=True, horizontal_alignment="distribute"):
        for key, label, icon, action, args, pages in BOTTOM_NAV[role]:
            st.button(label, key=key, icon=icon, type="primary" if page in pages else "tertiary", on_click=action, args=args)


def _connections():
    (broker_apps_page if access.is_broker() else connections_page).render()


# Every page. Who can open each one is in app/access.py.
PAGES = {"home": home.render, "deal": deal.render, "dashboard": dashboard.render, "connections": _connections,
         "settings": settings.render, "memos": memos_page.render, "employees": employees_page.render,
         "add_employee": add_employee.render, "access_log": access_log_page.render}


if not db.DB_PATH.exists():  # a new server, such as Streamlit Community Cloud: start from the sample data
    import seed
    with st.spinner("Setting up the sample data for the first time..."):
        seed.create_if_missing(db.DB_PATH)
if not queries.database_ready():  # a database file with no deals in it: left alone, never replaced
    st.title("CBRE AI Teammate")
    st.warning("The database has no sample deals. Stop the app, run this in the project folder, then start it again:")
    st.code(".venv/bin/python seed.py --reset")
    st.stop()
if queries.schema_version() < db.SCHEMA_VERSION:
    db.init_db()  # a database from an older version: add the new tables and columns (never touches the rows)

access.capture_link()
user = access.refresh()
if user is None:
    login.render()
else:
    access.follow_link()
    page = st.session_state.get("page")
    if page not in PAGES:
        page = st.session_state.page = access.home_page(user["role"])
    _top_bar(user)
    _bottom_nav(user["role"])
    allowed = access.allowed_page(page)
    # Messages always go in this one place, even when there are none, so a message coming or going never moves
    # the page below it. (When the deal tabs moved, the browser could keep the old ones on the next page.)
    with st.container(key="notices"):
        if st.session_state.get("access_notice"):
            st.info(st.session_state.pop("access_notice"))
        if allowed and user["role"] != ADMIN:
            rename.undo_bar()
    if allowed:
        PAGES[page]()
    else:
        access.not_available(access.PAGES[page])
    if user["role"] == ANALYST:
        assistant.render()
        new_deal.render_dialog()
    if user["role"] != ADMIN:
        quick_add.render_dialog()
