"""Moving between pages. Pages are kept in st.session_state, not in the URL.

These only say where to go. Whether the person may see it is checked when the page is drawn (app/access.py).
"""

import streamlit as st

# The last tab is styled as the gold AI tab in app/style.py.
ASK_AI_TAB = ":material/auto_awesome: Ask AI"


def go_start():
    """The first page for the person's role: Employees for an Administrator, Home for everyone else."""
    administrator = (st.session_state.get("user") or {}).get("role") == "Administrator"
    st.session_state.page = "employees" if administrator else "home"


def open_page(name):
    st.session_state.page = name


def open_memo(meeting_id=None, deal_id=None):
    """Start a new memo, about a meeting if one is given."""
    st.session_state.page = "memos"
    st.session_state.memo_start = {"meeting_id": meeting_id, "deal_id": deal_id}


def go_home():
    """Go to Home: the project strip and what needs the person today."""
    st.session_state.page = "home"


def go_all_deals():
    """Go to the All deals dashboard, with any stat-card filter cleared."""
    st.session_state.page = "dashboard"
    st.session_state.deal_filter = None


def open_connections():
    st.session_state.page = "connections"


def open_settings():
    st.session_state.page = "settings"


def open_deal(deal_id):
    st.session_state.deal_id = deal_id
    st.session_state.page = "deal"


def open_deal_at(deal_id, tab="Review", flag_id=None):
    """Open a deal on a given tab, and scroll to one flag's decision card if flag_id is given."""
    open_deal(deal_id)
    st.session_state.deal_tabs = tab
    st.session_state.focus_flag = flag_id


def open_document(deal_id, document_id=None):
    """Open a deal's Documents tab and bring one file's card into view."""
    open_deal_at(deal_id, "Documents")
    st.session_state.focus_document = document_id


def open_dialog(name):
    """Only one dialog can be open at a time, so opening one closes any other."""
    st.session_state.open_dialog = name


def close_dialog():
    st.session_state.open_dialog = None


def dialog_is_open(name):
    return st.session_state.get("open_dialog") == name
