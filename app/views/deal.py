"""Deal workspace: a header card, then the tabs. An analyst has them all; a broker has OM and Recommendations."""

from html import escape

import streamlit as st

from app import access, images, nav, om_status, queries, style
from app.views import ask_ai, data_tab, documents_tab, home, om_tab, recommendations_tab, rename, review
from services import deals, metrics

ASK_AI_TAB = nav.ASK_AI_TAB


def tab_labels(document_count):
    """The tabs. Documents carries a count badge. Ask AI stays last (it is styled as the gold AI tab)."""
    return ["Review", f"Documents :gray-badge[{document_count}]", "Data", "Recommendations", "OM", ASK_AI_TAB]


def header_line(deal, units, documents):
    """'Industrial · Location · 12 units · 154,600 SF · Extracted 3 hours ago', using only what is saved."""
    parts = [deal["property_type"], deal["submarket"]]
    if units:
        parts.append(f"{len(units)} units")
        sf = metrics.total_sf(units)
        parts.append(f"{sf:,.0f} SF" if sf else None)
        read = [doc for doc in documents if doc["used_for"] == "Rent roll"]
        ago = metrics.time_ago(read[0]["received_at"]) if read else ""
        parts.append(f"Extracted {ago}" if ago else None)
    else:
        parts.append("No numbers yet")
    return " · ".join(part for part in parts if part)


def _header(deal, units, documents):
    broker = access.is_broker()  # a calmer header: no file names, but the progress, which includes the analyst's work
    chips = "" if broker else "".join(f'<span class="chip">from {escape(doc["filename"])}</span>'
                    for doc in documents if doc["used_for"] == "Rent roll")
    picture, is_photo = images.picture(deal)
    with st.container(border=True, key="deal_header"):
        with st.container(key="deal_top", horizontal=True, horizontal_alignment="distribute", vertical_alignment="top"):
            with st.container(key="deal_id", horizontal=True, vertical_alignment="center"):
                st.markdown(f'<img class="deal-thumb" src="{picture}" alt="{"Photo" if is_photo else "Illustration"} of the '
                            'property">', unsafe_allow_html=True, width="content")
                with st.container(key="deal_name_col"):
                    if rename.is_editing("header", deal["id"]):
                        rename.form(deal, "header")
                    else:
                        with st.container(key="deal_name_row", horizontal=True, vertical_alignment="center"):
                            st.markdown(f'<div class="deal-title">{escape(deal["name"])}{chips}</div>', unsafe_allow_html=True,
                                        width="content")
                            rename.pencil(deal, "header")
                    style.html(f'<div class="deal-meta">{escape(header_line(deal, units, documents))}</div>')
            om = om_status.state(deal["id"])
            st.markdown(f'<div class="deal-pills">{style.pill(deal["status"])}{om_status.badge_html(om)}'
                        '</div>', unsafe_allow_html=True, width="content")
        if broker:
            style.html(f'<div class="deal-progress">{home.broker_progress_html(queries.projects(deal["id"])[0], om)}</div>')
        _change_photo(deal, is_photo)


def _change_photo(deal, is_photo):
    """A small upload that swaps the illustration for a real photo of the property. Saved only on Save."""
    with st.popover("Change photo", icon=":material/photo_camera:", key="change_photo"):
        st.caption("A PNG, JPEG or WebP picture up to 5 MB. Sample data only: use a photo you are free to share."
                   + ("" if is_photo else " Until then, Home shows an illustration for the property type."))
        round_ = st.session_state.get("photo_round", 0)  # a new key after each save empties the uploader
        upload = st.file_uploader("Property photo", type=["png", "jpg", "jpeg", "webp"], key=f"photo_upload_{round_}")
        if st.button("Save photo", key="save_photo", type="primary", disabled=upload is None):
            try:
                deals.set_photo(deal["id"], upload.name, upload.getvalue())
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.session_state.photo_round = round_ + 1
                st.rerun()


def render():
    deal = queries.get_deal(st.session_state.get("deal_id"))
    broker = access.is_broker()
    with st.container(key="breadcrumb", horizontal=True, vertical_alignment="center"):
        if broker:
            st.button("Home", key="back_to_home", type="tertiary", on_click=nav.go_home)
        else:
            st.button("All deals", key="back_to_deals", type="tertiary", on_click=nav.go_all_deals)
        name = escape(deal["name"]) if deal else "Deal not found"
        st.markdown(f'<div class="crumb"><span class="sep">›</span><span class="here">{name}</span></div>',
                    unsafe_allow_html=True, width="content")
    if deal is None:
        st.warning("That deal could not be found.")
        return
    if not access.tab_allowed(st.session_state.get("deal_tabs")):  # a broker followed a link to an analyst's tab
        access.not_available((access.ANALYST,), deal["id"])
        return
    units, documents = queries.deal_units(deal["id"]), queries.deal_documents(deal["id"])
    _header(deal, units, documents)

    if broker:
        om, recommendations = st.tabs(list(access.BROKER_TABS), key="deal_tabs", on_change="rerun")
        with om:
            om_tab.render(deal)
        with recommendations:
            recommendations_tab.render(deal)
        return
    labels = tab_labels(len(documents))
    st.session_state.documents_tab_label = labels[1]
    if st.session_state.get("deal_tabs") == "Documents":  # a link that does not know the count badge
        st.session_state.deal_tabs = labels[1]
    # on_change="rerun" makes the tabs keep their state, which lets a link switch tabs.
    review_tab, docs_tab, data, recommendations, om, ask_ai_tab = st.tabs(labels, key="deal_tabs", on_change="rerun")
    with review_tab:
        review.render(deal)
    with docs_tab:
        documents_tab.render(deal)
    with data:
        data_tab.render(deal)
    with recommendations:
        recommendations_tab.render(deal)
    with om:
        om_tab.render(deal)
    with ask_ai_tab:
        ask_ai.render(deal)
    _scroll_to_flag(st.session_state.pop("focus_flag", None))
    _keep_active_tab_in_view()


def _keep_active_tab_in_view():
    """On a phone or tablet the tab bar scrolls sideways: bring the selected tab into view after each load or tap."""
    st.html("""<script>
    (function () {
      const doc = window.parent.document || document;
      function show() {
        const tab = doc.querySelector('.stTabs [role="tab"][aria-selected="true"]');
        const list = tab && tab.closest('[role="tablist"]');
        if (!tab || !list || list.scrollWidth <= list.clientWidth) return;
        list.scrollTo({left: tab.offsetLeft - (list.clientWidth - tab.offsetWidth) / 2, behavior: "smooth"});
      }
      setTimeout(show, 300);
      doc.querySelectorAll('.stTabs [role="tab"]').forEach(t => t.addEventListener("click", () => setTimeout(show, 150)));
    })();
    </script>""", unsafe_allow_javascript=True)


def _scroll_to_flag(flag_id):
    """Coming from a Home flag: bring that flag's decision card into view and outline it for a moment."""
    if flag_id is None:
        return
    st.html(f"""<script>
    setTimeout(function () {{
      const card = document.querySelector(".st-key-flagcard_open_{int(flag_id)}");
      if (!card) return;
      card.scrollIntoView({{behavior: "smooth", block: "center"}});
      card.classList.add("flag-focus");
      setTimeout(function () {{ card.classList.remove("flag-focus"); }}, 2500);
    }}, 400);
    </script>""", unsafe_allow_javascript=True)
