"""Access log (Administrator): every account change and sign-in, newest first. Never deal content."""

from html import escape

import streamlit as st

from app import style
from app.views import home
from app.views.employees_page import people_only_note
from services import employees, feed

ALL, CHANGES, SIGN_INS = "Everything", "Account changes", "Sign-ins"
LIMIT = 300


def _when(text, now):
    moment = feed.from_utc(text, now)
    return f"{moment:%b} {moment.day}, {moment.year}, {feed.clock(moment)}"


def _entry(row, now):
    signing_in = row["action"] in employees.SIGN_IN_ACTIONS
    who = "" if signing_in else f'<span class="log-by">by {escape(row["actor_name"])}</span>'
    detail = f'<div class="log-detail">{escape(row["detail"])}</div>' if row["detail"] else ""
    return (f'<li><div class="log-line"><b>{escape(row["action"])}</b><span>{escape(row["employee_name"] or "")}</span>{who}'
            f'<time>{escape(_when(row["created_at"], now))}</time></div>{detail}</li>')


def render():
    st.header("Access log")
    people_only_note()
    show = st.segmented_control("Show", (ALL, CHANGES, SIGN_INS), default=ALL, key="log_show", label_visibility="collapsed")
    rows = employees.log_rows(limit=LIMIT)
    if show in (CHANGES, SIGN_INS):
        rows = [row for row in rows if (row["action"] in employees.SIGN_IN_ACTIONS) == (show == SIGN_INS)]
    if not rows:
        st.info("Nothing to show yet.")
        return
    now = home.local_now()
    style.html(f'<ul class="access-log">{"".join(_entry(row, now) for row in rows)}</ul>')
    st.caption(f"Newest first, from the latest {LIMIT} entries. Entries cannot be changed or deleted here.")
