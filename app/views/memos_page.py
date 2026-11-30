"""Memos (brokers): daily memos and meeting memos. Only the broker who wrote a memo sees it.

"Tidy my notes with AI" uses 1 Gemini request, only on click. Its result is a draft: Accept puts it in the
notes box, Discard drops it, and nothing is saved until the person presses Save memo. Nothing is ever sent.
"""

import logging
from datetime import date
from html import escape

import streamlit as st

from app import icons, queries, style
from app.views import home
from services import feed, gemini, memos

log = logging.getLogger(__name__)
KIND_LABELS = {memos.DAILY: "Daily memo", memos.MEETING: "Meeting memo"}
FORM_KEYS = ("memo_kind", "memo_day", "memo_title", "memo_body", "memo_deal", "memo_meeting")


def _meetings(today):
    """{meeting ID: 'Mon Nov 30, 3:00 PM - Client call (Dana Reyes)'}, newest first, plus the meeting rows by ID."""
    rows = {row["id"]: dict(row, start=feed.local(row["starts_at"], row["source"], today)) for row in queries.meetings()}
    labels = {}
    for meeting_id, row in sorted(rows.items(), key=lambda pair: pair[1]["start"], reverse=True):
        who = f" ({row['client_name']})" if row["client_name"] else ""
        labels[meeting_id] = f"{row['start']:%a %b} {row['start'].day}, {feed.clock(row['start'])} - {row['title']}{who}"
    return labels, rows


# ---------- opening and closing the editor ----------

def _open_editor(memo=None, meeting=None, deal_id=None):
    """Fill in the editor: an existing memo, a memo about a meeting, or today's daily memo."""
    today = home.local_now().date()
    if memo:
        values = (memo["kind"], date.fromisoformat(memo["memo_date"]), memo["title"], memo["body"], memo["deal_id"],
                  memo["meeting_id"])
    elif meeting:
        who = f" with {meeting['client_name']}" if meeting["client_name"] else ""
        values = (memos.MEETING, meeting["start"].date(), f"{meeting['title']}{who}"[:memos.TITLE_MAX], "",
                  deal_id or meeting["deal_id"], meeting["id"])
    else:
        values = (memos.DAILY, today, f"Daily memo, {today:%b} {today.day}", "", deal_id, None)
    st.session_state.update(zip(FORM_KEYS, values))
    st.session_state.memo_editing = memo["id"] if memo else "new"
    for key in ("memo_tidied", "memo_error", "memo_ai_message", "memo_confirm_delete"):
        st.session_state.pop(key, None)


def _close_editor():
    for key in ("memo_editing", "memo_tidied", "memo_error", "memo_ai_message", *FORM_KEYS):
        st.session_state.pop(key, None)


def _save():
    state, editing = st.session_state, st.session_state.memo_editing
    kind = state.memo_kind or memos.DAILY
    values = (kind, state.memo_day, state.memo_title, state.memo_body, state.memo_deal,
              state.get("memo_meeting") if kind == memos.MEETING else None)
    try:
        memos.create(*values) if editing == "new" else memos.update(editing, *values)
    except ValueError as error:
        state.memo_error = str(error)
        return
    _close_editor()
    state.memo_flash = "Memo saved."


# ---------- tidy with AI ----------

def _tidy():
    """One Gemini request. The result waits as a draft; the notes are not touched."""
    state = st.session_state
    state.pop("memo_tidied", None)
    try:
        state.memo_tidied = memos.tidy(state.memo_body)
        message = None
    except gemini.GeminiQuotaError as error:
        message = f"The AI's daily quota is used up, so nothing was tidied. {error}"
    except gemini.GeminiBusyError:
        message = "The AI is busy or rate-limited at the moment. Try again in a minute."
    except (gemini.GeminiError, ValueError) as error:  # our own limit, an unusable reply, or empty notes
        message = str(error)
    except Exception:
        log.exception("Tidying a memo failed")
        message = "The AI couldn't tidy your notes just now. Your notes are unchanged."
    state.memo_ai_message = message


def _accept():
    st.session_state.memo_body = st.session_state.pop("memo_tidied")["text"]


def _discard():
    st.session_state.pop("memo_tidied", None)


def _tidied_draft(tidied):
    with st.container(border=True, key="memo_draft"):
        style.html(f'<span class="ai-label">{icons.SPARKLE} AI-drafted from your notes</span>')
        _show_text(tidied["text"])
        if tidied["removed"]:
            count = tidied["removed"]
            st.warning(f"{count} line{'s were' if count != 1 else ' was'} left out because of a number that is not in your "
                       "notes. Check that nothing you need is missing.")
        st.caption("A draft: check it against your notes. Accept replaces the notes above; nothing is saved until you "
                   "press Save memo, and nothing is ever sent.")
        with st.container(horizontal=True):
            st.button("Accept", key="memo_accept", type="primary", icon=":material/check:", on_click=_accept)
            st.button("Discard", key="memo_discard", icon=":material/close:", on_click=_discard)


# ---------- the page ----------

def _show_text(text):
    """Bullets and bold as written. Images are shown as text, so a memo never loads anything from the web."""
    st.markdown(text.replace("$", "\\$").replace("![", "!\\["))


def _editor(labels):
    state = st.session_state
    new = state.memo_editing == "new"
    for key in FORM_KEYS:  # keep each value even while its field is not on the page
        if key in state:
            state[key] = state[key]
    with st.container(border=True, key="memo_editor"):
        style.html(f'<div class="card-title">{"New memo" if new else "Edit memo"}</div>')
        kind = st.segmented_control("Type", memos.KINDS, key="memo_kind", format_func=KIND_LABELS.get,
                                    label_visibility="collapsed")
        left, right = st.columns([2, 1])
        left.text_input("Title", key="memo_title", max_chars=memos.TITLE_MAX)
        right.date_input("Date", key="memo_day")
        if kind == memos.MEETING:
            if labels:
                st.selectbox("Meeting", list(labels), index=None, format_func=labels.get, key="memo_meeting",
                             placeholder="Choose a meeting")
            else:
                st.caption("You have no meetings yet. Add one on Home with Add meeting.")
        names = dict(queries.deal_choices())
        st.selectbox("Deal (optional)", list(names), index=None, format_func=names.get, key="memo_deal", placeholder="No deal")
        st.text_area("Notes", key="memo_body", height=240, max_chars=memos.BODY_MAX,
                     placeholder="- Start a line with a dash for a bullet\n- **Two stars** make text bold",
                     help="Start a line with '- ' for a bullet. Put ** on both sides of words to make them bold.")
        st.button("Tidy my notes with AI", key="memo_tidy", icon=":material/auto_awesome:", on_click=_tidy)
        st.caption("Optional. Uses 1 AI request and sends only these notes to Gemini, when you click. You then accept or "
                   "discard the draft.")
        if state.get("memo_ai_message"):
            st.warning(state.memo_ai_message)
        if state.get("memo_tidied"):
            _tidied_draft(state.memo_tidied)
        error = state.pop("memo_error", None)
        if error:
            st.error(error)
        with st.container(horizontal=True, key="memo_buttons"):
            st.button("Save memo", key="memo_save", type="primary", icon=":material/save:", on_click=_save)
            st.button("Cancel", key="memo_cancel", on_click=_close_editor)


def _ask_delete(memo_id):
    st.session_state.memo_confirm_delete = memo_id


def _delete(memo_id):
    try:
        memos.delete(memo_id)
        st.session_state.memo_flash = "Memo deleted."
    except ValueError as error:
        st.session_state.memo_flash = str(error)
    st.session_state.pop("memo_confirm_delete", None)
    if st.session_state.get("memo_editing") == memo_id:
        _close_editor()


def _card(memo, labels):
    day = date.fromisoformat(memo["memo_date"])
    chips = [KIND_LABELS[memo["kind"]]]
    if memo["meeting_id"]:
        chips.append(labels.get(memo["meeting_id"], memo["meeting_title"]))
    if memo["deal_name"]:
        chips.append(feed.short_name(memo["deal_name"]))
    with st.container(border=True, key=f"memo_card_{memo['id']}"):
        style.html(f'<div class="memo-head"><span class="memo-title">{escape(memo["title"])}</span>'
                   f'<span class="memo-day">{day:%a %b} {day.day}, {day.year}</span></div>'
                   f'<div class="memo-chips">{"".join(f"<span class=chip>{escape(chip)}</span>" for chip in chips)}</div>')
        with st.container(key=f"memo_text_{memo['id']}"):
            _show_text(memo["body"])
        with st.container(horizontal=True, key=f"memo_actions_{memo['id']}", vertical_alignment="center"):
            if st.session_state.get("memo_confirm_delete") == memo["id"]:
                st.markdown("Delete this memo? This cannot be undone.", width="content")
                st.button("Yes, delete", key=f"memo_yes_{memo['id']}", type="primary", on_click=_delete, args=(memo["id"],))
                st.button("Keep it", key=f"memo_no_{memo['id']}", on_click=_ask_delete, args=(None,))
            else:
                st.button("Edit", key=f"memo_edit_{memo['id']}", icon=":material/edit:", on_click=_open_editor, args=(memo,))
                st.button("Delete", key=f"memo_delete_{memo['id']}", icon=":material/delete:", on_click=_ask_delete,
                          args=(memo["id"],))


def render():
    labels, rows = _meetings(home.local_now().date())
    start = st.session_state.pop("memo_start", None)
    if start is not None:  # "Write memo" on a meeting, or "Write a memo" on Home
        _open_editor(meeting=rows.get(start["meeting_id"]), deal_id=start["deal_id"])
    with st.container(key="page_head", horizontal=True, horizontal_alignment="distribute", vertical_alignment="center"):
        st.header("Memos", width="content")
        st.button("New memo", key="memo_new", type="primary", icon=":material/edit_note:", on_click=_open_editor)
    st.caption("Your own notes. Only you can see them, and they are never sent to anyone.")
    flash = st.session_state.pop("memo_flash", None)
    if flash:
        st.success(flash)
    if "memo_editing" in st.session_state:
        _editor(labels)
    search = st.text_input("Search memos", key="memo_search", placeholder="Title, notes, deal or meeting")
    found = memos.find(search)
    if not found:
        st.info("No memos match your search." if search.strip() else
                "No memos yet. Press New memo to write today's, or Write memo on a meeting on Home.")
    for memo in found:
        _card(memo, labels)
