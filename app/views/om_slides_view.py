"""The OM tab's Slides view: the slides in the template's order and an editor for one slide at a time.

Desktop and tablet: the slide list on the left, the editor on the right. Phones: Previous / Next with
"Slide 1 of 19" (CSS hides the list). Each slide shows only what it needs, in plain words.

Gemini: "Draft with AI" uses 1 request for the slide's text; "Upload many photos at once (AI places them)"
uses 1 per 8 photos. Take photo, Upload photo, choosing a photo, Replace, Remove, Save and Approve use none.
"""

import zlib
from html import escape
from pathlib import Path

import streamlit as st
from streamlit.errors import StreamlitAPIException

from app import access, om_status, queries, style
from services import om_assets, om_design, om_drafting, om_export, om_slides, om_slots

DOT = {"green": "🟢", "amber": "🟠", "red": "🔴"}
PILL = {"green": "approved", "amber": "needs-review", "red": "flag"}
PHOTO_TYPES = ["png", "jpg", "jpeg", "webp"]
FILLED_BY = {"document_field": "the deal's documents", "calculated": "a calculation in code", "broker_input": "you",
             "broker_photo": "you (your photo)", "ai_text": "an AI draft", "research": "accepted research",
             "fixed": "fixed wording", "client_reply": "the client's reply", "client_document": "a client document",
             "sourced": "the AI Teammate (a sourced fact)"}


def _tab():
    from app.views import om_tab  # here: om_tab imports this module
    return om_tab


def _key(slot_id):
    return slot_id.replace(".", "_")


def go_to(slide_id):
    st.session_state.om_slide = slide_id
    st.session_state.pop("om_photo_mode", None)


@st.cache_data(max_entries=300, show_spinner=False)
def _framed(path, modified, ratio, fit):
    """The photo in its slide frame: whole on the stone backing, or cut only if the broker chose Fill (cached)."""
    return om_assets.preview(path, ratio, fit)


@st.cache_data(max_entries=300, show_spinner=False)
def _thumb(path, modified):
    """A small square-ish thumbnail for the photo grid, the whole photo on the backing."""
    return om_assets.preview(path, 4 / 3, "whole", width=360)


def _chip(size, frame, fit="whole"):
    """'Good' or 'Low resolution' for this photo at this frame's print size, with a plain warning when low."""
    label, dpi = om_assets.resolution(size, frame, fit)
    kind = "approved" if label == "Good" else "needs-review"
    style.html(f'<div class="res-chip">{style.pill(label, kind)}<span>{dpi} dpi at print size</span></div>')
    if label != "Good":
        st.caption("Low resolution: it may look blurry on a full-page slide. You can still use it.")


# ---------- the list (desktop) and the stepper (phones, and above the editor everywhere) ----------

def _list(rows, index, thumbs):
    """Every slide: a thumbnail from the same 200 dpi render, its status colour and its badges."""
    with st.container(key="om_slide_list"):
        style.section_title(f"Slides ({len(rows)})")
        for i, row in enumerate(rows):
            badges = " ".join(f":orange-badge[{b}]" for b in row.badges)
            selected = "on_" if i == index else ""
            with st.container(key=f"om_slide_item_{selected}{row.colour}_{row.slide.id}", horizontal=True,
                              vertical_alignment="center"):
                thumb = thumbs.get(row.slide.id)
                if thumb is not None:
                    st.image(str(thumb), width=88)
                st.button(f"{DOT[row.colour]} {row.number}. {row.slide.title} {badges}".strip(), key=f"om_slide_btn_{row.slide.id}",
                          type="primary" if i == index else "tertiary", on_click=go_to, args=(row.slide.id,), width="stretch")


def _stepper(rows, index):
    row = rows[index]
    with st.container(key="om_stepper", horizontal=True, vertical_alignment="center", horizontal_alignment="distribute"):
        st.button("Previous", key="om_slide_prev", icon=":material/arrow_back:", disabled=index == 0,
                  on_click=go_to, args=(rows[max(index - 1, 0)].slide.id,))
        st.markdown(f'<div class="om-step"><b>{escape(row.slide.title)}</b><span>Slide {index + 1} of {len(rows)}</span></div>',
                    unsafe_allow_html=True, width="content")
        st.button("Next", key="om_slide_next", icon=":material/arrow_forward:", disabled=index >= len(rows) - 1,
                  on_click=go_to, args=(rows[min(index + 1, len(rows) - 1)].slide.id,))


# ---------- one item on the slide ----------

def _source_line(item):
    """One small line: who or what filled this item (document, calculation, AI draft, broker)."""
    if item.status == "empty":
        need = "; ".join(item.needs)
        return f"Not filled yet{': needs ' + need if need else ''}"
    source = item.source or {}
    who = FILLED_BY.get(source.get("kind"), "unknown")
    detail = f" ({source['detail']})" if source.get("detail") else ""
    approved = f" · approved by {source['approved_by']}" if source.get("approved_by") and item.approved else ""
    return f"Filled by {who}{detail}{approved}"


def _item_head(item):
    status = _tab().STATUS_LABELS[item.status]
    style.html(f'<div class="om-item-head"><span class="om-item-what">{escape(item.slot.label)}</span>'
               f'{style.pill(status, _tab().STATUS_PILLS[item.status])}'
               f'{"" if item.slot.required else style.pill("Optional", "other")}</div>')


def _text_item(deal_id, item, user):
    if item.slot.id == "property.name" and (item.source or {}).get("kind") == "document_field":
        style.html(f'<div class="om-value">{escape(str(item.display))}</div>')
        st.caption("This is the deal's name. Rename it with the pencil next to the name at the top: it changes everywhere.")
        return
    current = "\n".join(item.value) if isinstance(item.value, list) else str(item.value or "")
    version = zlib.crc32(f"{item.status}{current}".encode())  # a new value (an AI draft, an undo) gets a fresh box
    hint = "One point per line." if item.slot.type == "bullets" else None
    text = st.text_area(item.slot.label, current, key=f"om_text_{_key(item.slot.id)}_{version}", help=hint,
                        height=140 if item.slot.type == "bullets" or len(current) > 120 else 96, label_visibility="collapsed",
                        placeholder=item.slot.broker_question or f"Type the {item.slot.label.lower()}")
    if st.button("Save", key=f"om_text_save_{_key(item.slot.id)}", icon=":material/save:",
                 disabled=not text.strip() or text.strip() == current.strip()):
        try:
            om_slots.set_value(deal_id, item.slot.id, text, user)
        except om_slots.InvalidValue as error:
            _tab().flash("error", str(error))
        else:
            _tab().flash("success", f"{item.slot.label} saved. Approve the slide when it is right.")
        refresh()


def _number_item(item):
    if item.status != "empty":
        style.html(f'<div class="om-value">{escape(str(item.display)[:400])}</div>')
    if item.slot.id == "financial.sale_price":
        st.button("Set the price" if item.status == "empty" else "Change the price", key="om_slide_price",
                  icon=":material/sell:", on_click=_tab()._go_view, args=("Pricing",))
    _tab()._how(item)


# ---------- photos ----------

def _mode(slot_id):
    mode = st.session_state.get("om_photo_mode") or {}
    return mode if mode.get("slot") == slot_id else {}


def _set_mode(slot_id, how, replace=None):
    st.session_state.om_photo_mode = {"slot": slot_id, "how": how, "replace": replace,
                                      "round": st.session_state.get("om_photo_round", 0)}


def _done(message, kind="success"):
    st.session_state.pop("om_photo_mode", None)
    st.session_state.om_photo_round = st.session_state.get("om_photo_round", 0) + 1
    _tab().flash(kind, message)
    refresh()


def refresh():
    """After a save: reload only the slide's fields (no full-page flash). The whole page reloads only when the
    slide's colour changed, so the slide list, its badges and the OM % stay right."""
    deal_id, slide_id = st.session_state.get("deal_id"), st.session_state.get("om_slide")
    before = st.session_state.get("om_slide_colour")
    rows = {r.slide.id: r for r in om_slides.rows(om_status.state(deal_id))} if deal_id else {}
    if slide_id in rows and rows[slide_id].colour == before:
        try:
            st.rerun(scope="fragment")
        except StreamlitAPIException:  # not inside a fragment run (for example in tests): reload the page
            pass
    st.rerun()


def _photo_item(deal_id, slide, item, user, library):
    slot, key = item.slot, _key(item.slot.id)
    frame = om_export.photo_frame(slide.layout, slot)
    ratio = frame[0] / frame[1]
    mode = _mode(slot.id)
    photos = [a for a in item.photos if om_assets.full_path(a["file_path"]).exists()]
    if photos:
        columns = st.columns(min(len(photos), 2))
        for i, asset in enumerate(photos):
            path, fit = om_assets.full_path(asset["file_path"]), asset.get("fit") or "whole"
            with columns[i % len(columns)], st.container(key=f"om_slot_photo_{asset['id']}"):
                st.image(_framed(str(path), path.stat().st_mtime, round(ratio, 3), fit), width="stretch",
                         caption="As it will look on the slide" + (" · Sample illustration" if asset.get("sample") else ""))
                _chip(om_assets.image_size(path), frame, fit)
                choice = st.segmented_control("Photo fit", ["Show whole photo (default)", "Fill the frame (crops)"],
                                              default="Fill the frame (crops)" if fit == "fill" else "Show whole photo (default)",
                                              key=f"om_photo_fit_{asset['id']}", label_visibility="collapsed")
                wanted = "fill" if choice == "Fill the frame (crops)" else "whole"
                if choice and wanted != fit:
                    om_assets.set_fit(deal_id, asset["id"], wanted, user)
                    _done("The photo now fills its frame (the edges are cut)." if wanted == "fill"
                          else "The whole photo is shown again.", "info")
                with st.container(horizontal=True):
                    st.button("Replace", key=f"om_photo_replace_{asset['id']}", icon=":material/swap_horiz:",
                              on_click=_set_mode, args=(slot.id, "choose", asset["id"]))
                    if st.button("Remove", key=f"om_photo_remove_{asset['id']}", icon=":material/delete:"):
                        om_assets.take_off_slot(deal_id, asset["id"], user)
                        _done("Photo removed from the slide. It is still in this deal's photos.", "info")
    if len(photos) >= slot.count and not mode:
        return
    replace = mode.get("replace")
    if replace:
        st.caption("Pick the new photo. The old one stays in this deal's photos.")
    else:
        left = slot.count - len(photos)
        st.caption(f"Add {left} {' or '.join(om_slides.PHOTO_WORDS[k] for k in slot.photo_kinds)} photo{'s' if left != 1 else ''}. "
                   "The whole photo is shown, never cut; you can choose Fill afterwards.")
    with st.container(horizontal=True, key=f"om_photo_ways_{key}"):
        st.button("Take photo", key=f"om_photo_take_{key}", icon=":material/photo_camera:", type="primary",
                  on_click=_set_mode, args=(slot.id, "camera", replace))
        st.button("Upload photo", key=f"om_photo_upload_{key}", icon=":material/upload:", type="primary",
                  on_click=_set_mode, args=(slot.id, "upload", replace))
        if mode:
            st.button("Cancel", key=f"om_photo_cancel_{key}", on_click=lambda: st.session_state.pop("om_photo_mode", None))
    _capture(deal_id, slot, key, mode, ratio, frame, user)
    _grid(deal_id, slot, key, replace, library, user)


def _where(asset, labels):
    return labels.get(asset["slot_id"], "Not used") if asset["slot_id"] else "Not used"


def _grid(deal_id, slot, key, replace, library, user):
    """"This deal's photos": thumbnails with where each is used; one tap places it here."""
    others = [a for a in library if a["slot_id"] != slot.id and om_assets.full_path(a["file_path"]).exists()]
    if not others:
        return
    from app import om_status
    labels = {sid: s.slot.label for sid, s in om_status.state(deal_id).slots.items()}
    style.html("<div class='grid-title'>This deal&#x27;s photos</div>")
    with st.container(key=f"om_photo_grid_{key}"):
        columns = st.columns(4)
        for i, asset in enumerate(others):
            path = om_assets.full_path(asset["file_path"])
            with columns[i % 4], st.container(key=f"om_grid_{key}_{asset['id']}"):
                st.image(_thumb(str(path), path.stat().st_mtime), width="stretch")
                where = _where(asset, labels)
                style.html(f'<div class="grid-badge {"used" if asset["slot_id"] else ""}">{escape(where)}</div>')
                if st.button("Use here", key=f"om_grid_use_{key}_{asset['id']}", icon=":material/add_photo_alternate:",
                             width="stretch", help=f"Put this photo on {slot.label}" + (f" (it moves from {where})" if asset["slot_id"] else "")):
                    try:
                        om_assets.use_on_slot(deal_id, slot.id, asset["id"], user, replace_id=replace)
                    except ValueError as error:
                        _done(str(error), "error")
                    _done(f"Photo placed on {slot.label}. Approve the slide when it looks right.")


def _capture(deal_id, slot, key, mode, ratio, frame, user):
    """The camera or the file picker, once the person chose one, then a preview and "Use this photo"."""
    if mode.get("how") not in ("camera", "upload"):
        return
    round_ = mode.get("round", 0)
    if mode["how"] == "camera":
        shot = st.camera_input("Take a photo of the property", key=f"om_cam_{key}_{round_}",
                               help="Your browser asks for permission to use the camera. Needs https (or localhost).")
        name = "camera-photo.jpg"
    else:
        shot = st.file_uploader("Choose a photo (PNG, JPEG or WebP). On a phone this also offers the camera and your photos.",
                                type=PHOTO_TYPES, key=f"om_file_{key}_{round_}")
        name = shot.name if shot is not None else ""
    if shot is None:
        return
    import io
    data = shot.getvalue()
    try:
        st.image(om_assets.preview(io.BytesIO(data), ratio), width="stretch", caption="Preview: how it will look on the slide")
        _chip(om_assets.image_size(io.BytesIO(data)), frame)
    except Exception:
        st.warning("That file is not a readable picture. Try another one.")
        return
    if st.button("Use this photo", key=f"om_photo_save_{key}", type="primary", icon=":material/check:"):
        try:
            om_assets.add_to_slot(deal_id, slot.id, name, data, user, replace_id=mode.get("replace"))
        except ValueError as error:
            _done(str(error), "error")
        _done(f"Photo added to {slot.label}. Approve the slide when it looks right.")


# ---------- the editor for one slide ----------

def _draft_box(deal, row, state, user, email):
    targets = [i for i in row.items if om_slides.can_draft(i)]
    if not targets:
        return
    with st.container(key="om_slide_draft"):
        style.html('<span class="ai-label">AI · 1 request</span>')
        writable = [i for i in targets if i.status in ("empty", "ai-draft")]
        if st.button("Draft with AI", key="om_slide_draft_btn", icon=":material/auto_awesome:", disabled=not writable,
                     help="Writes this slide's text from the deal's data. It never replaces your own text or anything approved."):
            with st.spinner("Drafting this slide..."):
                try:
                    result = om_drafting.draft_all_text(deal["id"], queries.om_facts(deal["id"], email), state, user,
                                                        only={i.slot.id for i in targets})
                except Exception as exc:
                    _tab().flash("error", _tab().ai_error(exc))
                else:
                    lines = [f"Drafted: {', '.join(result['saved'])}. Check it, then approve." if result["saved"] else "Nothing new was drafted."]
                    _tab().flash("info", " ".join(lines + result["dropped"] + result["questions"]))
            refresh()
        if not writable:
            st.caption("This slide's text is yours or approved, so the AI leaves it alone.")
        with st.expander("Facts the AI will use"):
            facts = queries.om_facts(deal["id"], email)
            st.text(om_drafting.facts_text(facts))
            research = om_drafting.accepted_research(deal["id"])
            st.caption(f"Plus {len(research)} accepted research finding{'s' if len(research) != 1 else ''}."
                       if research else "No accepted research yet, so the location is not drafted.")


def _close_full_size():
    st.session_state.pop("om_full_size", None)


@st.dialog("Slide preview", width="large", on_dismiss=_close_full_size)
def _full_size(path, title):
    """The full 200 dpi render, sent as it is (st.image would shrink anything wider than 1460 px). Only on a click."""
    import base64
    data = base64.b64encode(Path(path).read_bytes()).decode()
    st.markdown(f"**{escape(title)}**")
    st.html(f'<img class="slide-full" src="data:image/png;base64,{data}" alt="{escape(title)}, full size">')
    st.caption("A draft rendering of the slide at 200 dpi. Close it to keep editing.")


def _preview(state, row, pages, fresh):
    """The slide at 200 dpi (PNG), shown at the full width of its column, with "Open full size"."""
    page = om_export.page_of(state, row.slide.id)
    if page >= len(pages):
        st.caption("The slide preview is being drawn...")
        return
    with st.container(key="om_slide_preview"):
        st.image(str(pages[page]), width="stretch",
                 caption="This slide as it looks now (draft)" + ("" if fresh else " · updating with your latest change"))
        if st.button("Open full size", key="om_preview_full", icon=":material/open_in_full:"):
            # Opened by the page, not by this refreshing preview, so the next refresh does not close it.
            st.session_state.om_full_size = (str(pages[page]), f"Slide {row.number} - {row.slide.title}")
            st.rerun()


def _editor(deal, row, state, user, email):
    library = queries.om_assets(deal["id"])
    om_assets.ensure_sample_files(library)
    with st.container(key="om_slide_editor"):
        style.html(f'<div class="slide-head">{style.pill(om_slides.COLOUR_WORDS[row.colour], PILL[row.colour])}'
                   f'<div class="slide-need">{escape(om_slides.needs_line(row.number, row.slide, state))}</div></div>')
        if not row.items:
            st.caption("This page is fixed wording or built by the app. Nothing to fill.")
        too_long = dict(om_design.too_long(state))  # text is never shrunk on the slide: it is flagged instead
        for item in row.items:
            with st.container(key=f"om_item_{_key(item.slot.id)}"):
                _item_head(item)
                if item.slot.id in too_long:
                    st.warning(f"Text too long: {too_long[item.slot.id]}")
                if item.slot.type == "photo":
                    _photo_item(deal["id"], row.slide, item, user, library)
                elif om_slides.is_text(item):
                    _text_item(deal["id"], item, user)
                else:
                    _number_item(item)
                style.html(f'<div class="om-source">{escape(_source_line(item))}</div>')
        _draft_box(deal, row, state, user, email)
        waiting = om_slides.waiting_items(state, row.slide)
        label = f"Approve this slide ({len(waiting)} item{'s' if len(waiting) != 1 else ''})" if waiting else "Approve this slide"
        if st.button(label, key="om_slide_approve", type="primary", icon=":material/done_all:", disabled=not waiting,
                     width="stretch"):
            om_slots.approve(deal["id"], waiting, user)
            _tab().flash("success", f"Slide {row.number} - {row.slide.title}: {len(waiting)} item{'s' if len(waiting) != 1 else ''} approved.")
            refresh()
        if not waiting:
            st.caption("Nothing on this slide is waiting for approval." if row.colour != "red" else
                       "Fill what is missing first; filled items can then be approved.")


# ---------- "Upload many photos at once (AI places them)": folded away ----------

def _many_photos(deal, state, user):
    deal_id = deal["id"]
    with st.expander("Upload many photos at once (AI places them)", expanded=bool(st.session_state.get("om_bulk_plan"))):
        st.caption(f"The AI looks at the photos (1 request per {om_assets.BATCH} photos) and the app proposes which slide each "
                   "goes on. Nothing is placed until you check the list and click Place them.")
        files = st.file_uploader("Photos (PNG, JPEG or WebP)", type=PHOTO_TYPES, accept_multiple_files=True,
                                 key=f"om_bulk_files_{st.session_state.get('om_bulk_round', 0)}")
        if st.button("Upload and propose places", key="om_bulk_go", icon=":material/auto_awesome:", disabled=not files):
            saved, problems = om_assets.add_photos(deal_id, [(f.name, f.getvalue()) for f in files], user)
            st.session_state.om_bulk_round = st.session_state.get("om_bulk_round", 0) + 1
            try:
                proposals = om_assets.sort_photos(deal_id)[0]
            except Exception as exc:
                _tab().flash("warning", f"{len(saved)} photo(s) saved, not placed. {_tab().ai_error(exc)}")
            else:
                st.session_state.om_bulk_plan = om_assets.plan_placement(deal_id, proposals)
                if problems:
                    _tab().flash("warning", " ".join(problems))
            st.rerun()
        plan = st.session_state.get("om_bulk_plan")
        if not plan:
            return
        names = {a["id"]: a.get("caption") or f"Photo {a['id']}" for a in queries.om_assets(deal_id)}
        style.html('<span class="ai-label">Proposed places: check before placing</span>')
        for step in plan:
            after = state.slots[step["slot_id"]].slot.label if step["slot_id"] in state.slots else "Not placed (no free slot)"
            st.markdown(f"- **{escape(names.get(step['asset_id'], str(step['asset_id'])))}** "
                        f"({om_assets.KIND_NAMES.get(step['kind'], 'not sure')}): Not placed → {escape(after)}")
        with st.container(horizontal=True):
            if st.button("Place them", key="om_bulk_apply", type="primary"):
                placed = om_assets.apply_plan(deal_id, plan, user)
                st.session_state.pop("om_bulk_plan")
                _tab().flash("success", f"{placed} photo(s) placed. Approve each slide when it looks right.")
                st.rerun()
            if st.button("Cancel", key="om_bulk_cancel"):
                st.session_state.pop("om_bulk_plan")
                _tab().flash("info", "Nothing placed. The photos are kept in this deal's photos.")
                st.rerun()


# ---------- the view ----------

def _current(state):
    rows = om_slides.rows(state)
    ids = [r.slide.id for r in rows]
    if st.session_state.get("om_slide") not in ids:
        st.session_state.om_slide = ids[0]
    return rows, ids.index(st.session_state.om_slide)


@st.fragment
def _fields(deal, user, email):
    """The selected slide's items. A save here reloads only this part (see refresh)."""
    if not access.is_current():  # the account changed since the page was drawn: reload all of it
        st.rerun(scope="app")
    _tab()._show_flash()
    state = om_status.state(deal["id"], email)
    rows, index = _current(state)
    st.session_state.om_slide_colour = rows[index].colour
    _editor(deal, rows[index], state, user, email)


def _preview_body(deal, email):
    state = om_status.state(deal["id"], email)
    rows, index = _current(state)
    pdf, fresh, _ = om_export.live_preview(deal["id"], state, queries.om_facts(deal["id"], email))
    pages = om_export.page_images(pdf) if pdf and Path(pdf).exists() else []
    with st.container(key="om_preview_pane"):
        _preview(state, rows[index], pages, fresh)


@st.fragment(run_every=2)
def _preview_live(deal, email):
    """The live slide, redrawn in the background after each change and picked up here every 2 seconds."""
    if not access.is_current():  # the account changed since the page was drawn: reload all of it
        st.rerun(scope="app")
    _preview_body(deal, email)


@st.fragment
def _preview_still(deal, email):
    _preview_body(deal, email)


def _preview_pane(deal, email):
    """Every tab is drawn on each run, so the 2-second refresh runs only while the OM tab is the one open."""
    (_preview_live if st.session_state.get("deal_tabs") == "OM" else _preview_still)(deal, email)


def render(state, deal, user, email):
    rows, index = _current(state)
    pdf, _, _ = om_export.live_preview(deal["id"], state, queries.om_facts(deal["id"], email))
    pages = om_export.page_images(pdf) if pdf and Path(pdf).exists() else []
    small = om_export.thumbnails(pages, width=180) if pages else []
    thumbs = {r.slide.id: small[om_export.page_of(state, r.slide.id)] for r in rows
              if om_export.page_of(state, r.slide.id) < len(small)}
    with st.container(key="om_slides_layout"):
        left, right = st.columns([1, 2.6], gap="medium")
        with left:
            _list(rows, index, thumbs)
        with right:
            _stepper(rows, index)
            with st.container(key="om_slide_body"):
                fields, preview = st.columns([1.05, 1], gap="medium")
                with preview:
                    _preview_pane(deal, email)
                with fields:
                    _fields(deal, user, email)
    _many_photos(deal, state, user)
    full = st.session_state.get("om_full_size")
    if full and Path(full[0]).exists():
        _full_size(*full)
