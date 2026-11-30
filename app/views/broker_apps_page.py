"""Connections for a broker: the apps they use for messages. All are simulated (services/broker_apps.py).

The market research sources are app-wide, so they stay on the analyst's Connections page.
"""

from html import escape

import streamlit as st

from app import style
from app.views.connections_page import INBOX_SOURCES, _inbox_card
from services import broker_apps
from services.connections import LICENSE_NOTE


def _app_card(app, provides, on):
    with st.container(border=True, key=f"conn_card_app_{app.id}"):
        head = st.container(horizontal=True, horizontal_alignment="distribute", vertical_alignment="center")
        head.markdown(f"**{app.icon} {app.name}**", width="content")
        head.markdown(style.pill("SIMULATED" if on else "Not connected", "simulated" if on else "other"),
                      unsafe_allow_html=True, width="content")
        style.html(f'<div class="conn-provides">{escape(provides)}</div>')
        st.caption("Connected as a demo. Its made-up message is on your Home page. " + LICENSE_NOTE if on else LICENSE_NOTE)
        st.button("Disconnect" if on else "Connect (simulated)", key=f"app_{'off' if on else 'on'}_{app.id}",
                  icon=":material/link_off:" if on else ":material/link:", type="secondary" if on else "primary",
                  on_click=broker_apps.set_connected, args=(app.id, not on))


def render():
    st.header("Connections")
    st.caption("Connect the apps you use to see their messages on Home. These are simulated: nothing signs in to a real "
               "account, no website is scraped, and nothing is ever sent.")
    style.section_title("Your apps")
    connected = broker_apps.connected()
    columns = st.columns(2, gap="medium")
    for index, (app, provides) in enumerate(broker_apps.available()):
        with columns[index % 2]:
            _app_card(app, provides, app.id in connected)
    style.section_title("Email and calendar")
    columns = st.columns(2, gap="medium")
    for index, source in enumerate(INBOX_SOURCES):
        with columns[index % 2]:
            _inbox_card(*source)
