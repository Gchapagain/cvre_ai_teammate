"""Who can open which page and deal tab. Checked every time a page is drawn, however the person got there:
a menu, a button, a link, or a page they were already on.

Links: ?page=home|dashboard|connections|memos|settings|employees|add_employee|access_log, or
?deal=<id>&tab=review|documents|data|recommendations|om|ask-ai. A link is kept until sign-in, then followed
with the same checks as any click.
"""

import streamlit as st

from app import nav
from services import employees, permissions
from services.permissions import ADMIN, ANALYST, BROKER

PAGES = {
    "home": (BROKER, ANALYST), "deal": (BROKER, ANALYST), "connections": (BROKER, ANALYST),
    "settings": (BROKER, ANALYST), "memos": (BROKER,), "dashboard": (ANALYST,),
    "employees": (ADMIN,), "add_employee": (ADMIN,), "access_log": (ADMIN,),
}
BROKER_TABS = ("OM", "Recommendations")
LINK_TABS = {"review": "Review", "documents": "Documents", "data": "Data", "recommendations": "Recommendations",
             "om": "OM", "ask-ai": nav.ASK_AI_TAB}
KEPT_OVER_SIGN_OUT = ("pending_link",)
SIGNED_OUT = "You were signed out: this account is disabled, or its access has changed. Ask an Administrator."


def home_page(role):
    return "employees" if role == ADMIN else "home"


# ---------- the signed-in person ----------

def start_session(user):
    """Someone just signed in. Nothing from an earlier session in this browser tab is kept, except a link to follow."""
    _clear()
    st.session_state.user = user
    st.session_state.page = home_page(user["role"])


def sign_out():
    _clear()


def _clear():
    kept = {key: st.session_state[key] for key in KEPT_OVER_SIGN_OUT if key in st.session_state}
    st.session_state.clear()
    st.session_state.update(kept)


def refresh():
    """The signed-in user, read again from the database on every page load, or None (with the reason to show).

    A disabled account is signed out. A changed role or a new broker takes effect straight away, and anything
    the session remembered about the old broker's deals (chats, open deals) is dropped.
    """
    user = st.session_state.get("user")
    if user is None:
        return None
    fresh = employees.session_user(user["id"], user["role"])
    if fresh is None:
        _clear()
        st.session_state.login_notice = SIGNED_OUT
        return None
    if (fresh["role"], fresh["owner_id"]) != (user["role"], user["owner_id"]):
        _clear()
        st.session_state.page = home_page(fresh["role"])
        st.session_state.access_notice = "Your access was changed by an Administrator, so you are back at the start."
    st.session_state.user = fresh
    return fresh


def is_current():
    """For parts of a page that refresh on their own: False when the account, role or broker has changed since."""
    user = st.session_state.get("user") or {}
    actor = permissions.current()
    return bool(user) and actor is not permissions.NOBODY and actor.owner_id == user["owner_id"]


def role():
    return (st.session_state.get("user") or {}).get("role")


def is_broker():
    return role() == BROKER


# ---------- one person, two roles ----------

def switch_role(new_role):
    """'Viewing as': change the role for this session. A page the new role can use stays open."""
    user = employees.session_user(st.session_state.user["id"], new_role)
    if user is None or user["role"] != new_role:  # they no longer have that role: the next refresh sorts it out
        return
    same_deals = user["owner_id"] == st.session_state.user["owner_id"]
    page = st.session_state.get("page", "home")
    if not same_deals:  # they work for another broker as an analyst: nothing carries over
        _clear()
    st.session_state.user = user
    for key in ("open_dialog", "renaming", "focus_flag", "focus_document"):
        st.session_state.pop(key, None)
    stays = new_role in PAGES.get(page, ()) and (page != "deal" or same_deals)
    st.session_state.page = page if stays else home_page(new_role)
    if stays and page == "deal":
        st.session_state.deal_tabs = "OM" if new_role == BROKER else "Review"


def switcher():
    """'Viewing as: Broker | Analyst' in the top bar, only for someone who has both roles."""
    user = st.session_state.user
    if len(user["roles"]) < 2:
        return False
    with st.container(key="role_switch", horizontal=True, vertical_alignment="center", width="content"):
        st.markdown('<div class="viewing-as">Viewing as:</div>', unsafe_allow_html=True, width="content")
        for choice in user["roles"]:
            current = choice == user["role"]
            st.button(choice, key=f"view_as_{choice.lower()}", type="primary" if current else "tertiary",
                      on_click=switch_role, args=(choice,), help="You are using this view" if current else None)
    return True


# ---------- links ----------

def capture_link():
    """Remember a ?page= or ?deal= link (through sign-in if needed) and take it out of the address bar."""
    params = st.query_params
    if "deal" in params or "page" in params:
        st.session_state.pending_link = {name: params[name] for name in ("page", "deal", "tab") if name in params}
        st.query_params.clear()


def follow_link():
    """Go where a captured link points. The page itself checks that this person may see it."""
    link = st.session_state.pop("pending_link", None)
    if not link:
        return
    nav.close_dialog()
    if "deal" in link:
        if link["deal"].isascii() and link["deal"].isdecimal() and len(link["deal"]) < 10:
            default = "om" if is_broker() else "review"
            nav.open_deal_at(int(link["deal"]), LINK_TABS.get(link.get("tab", default).lower(), LINK_TABS[default]))
    elif link["page"] in PAGES and link["page"] != "deal":
        st.session_state.page = link["page"]


# ---------- checks ----------

def allowed_page(page):
    return role() in PAGES.get(page, ())


def tab_allowed(tab):
    """A broker has two tabs. Tab names can carry a count ('Documents :gray-badge[2]')."""
    return not is_broker() or tab is None or tab in BROKER_TABS


def not_available(roles, deal_id=None):
    """The polite page for something another role uses. It names the role and offers a way on, never the content."""
    user = st.session_state.user
    with st.container(key="not_available", border=True):
        st.header(f"This is available to {permissions.people(roles)}")
        if user["role"] == ADMIN:
            st.write("Administrators manage people and access. Deals, documents, financials and OMs are not shown here.")
        elif roles == (ANALYST,):
            names = employees.analysts_of(user["id"]) if user["role"] == BROKER else []
            st.write("Analysts read the documents, check the numbers and resolve flags. What they finish shows up for "
                     "you as progress and OM completion."
                     + (f" Your analyst{'s' if len(names) > 1 else ''}: {', '.join(names)}." if names else ""))
            if user["role"] == BROKER and not names and ANALYST not in user["roles"]:
                st.write("No analyst works for you yet. An Administrator can assign one.")
        else:
            st.write("It is not part of the view you are using.")
        with st.container(horizontal=True):
            if deal_id is not None:
                st.button("Open this deal's OM", key="na_open_om", type="primary", on_click=nav.open_deal_at,
                          args=(deal_id, "OM"))
            st.button("Go to Employees" if user["role"] == ADMIN else "Go to Home", key="na_home", on_click=nav.go_start)
            other = next((r for r in roles if r in user["roles"] and r != user["role"]), None)
            if other:
                st.button(f"Switch to the {other} view", key="na_switch", on_click=switch_role, args=(other,))
