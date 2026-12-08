"""Login: a brand panel on the left and a sign-in card on the right. Choose a role first, then say who you are.

A prototype sign-in, not real security: no password is asked for or stored, and the Google and Microsoft
buttons do not contact anyone. An analyst also gives the Broker ID of the broker they work for.
"""

import streamlit as st

from app import access, icons, style
from services import employees
from services.permissions import ADMIN, ANALYST, BROKER

# The order the role buttons are shown in on this page only. Permissions and role names are unchanged.
LOGIN_ORDER = (BROKER, ANALYST, ADMIN)
ROLE_NOTES = {ADMIN: ("People and access", ":material/admin_panel_settings:"),
              BROKER: ("Your deals, OMs and memos", ":material/handshake:"),
              ANALYST: ("Documents, numbers and review", ":material/query_stats:")}
POINTS = [
    (icons.FLAG, "Flags problems, never hides them"),
    (icons.CITE, "Cites where every number came from"),
    (icons.APPROVE, "A person approves every result"),
]

# Layout that only applies while the login page is showing: a fixed left panel and a centred card.
PAGE_CSS = f"""
<style>
.block-container {{ max-width: none !important; padding: 0 var(--s4) var(--s4) calc(50% + var(--s4)) !important; }}
.login-left {{ position: fixed; inset: 0 50% 0 0; background: var(--green-dark); color: #ffffff; display: flex;
  flex-direction: column; justify-content: center; padding: 0 clamp(40px, 7vw, 112px); }}
.login-left .logo {{ display: flex; align-items: center; gap: 14px; }}
.login-left .logo svg {{ width: 40px; height: 40px; }}
.login-left .logo span {{ font-family: 'Fraunces', Georgia, serif; font-size: 2.4rem; font-weight: 600; color: #ffffff; }}
.login-left .tagline {{ font-size: 1.15rem; line-height: 1.6; color: #dfe7e2; margin: var(--s3) 0 var(--s5); max-width: 30rem; }}
.login-left .point {{ display: flex; align-items: center; gap: var(--s2); margin-bottom: var(--s3); font-size: 1.02rem; }}
.login-left .point .icon {{ display: flex; align-items: center; justify-content: center; width: 40px; height: 40px;
  flex: none; border-radius: 50%; background: rgba(201, 162, 39, 0.16); color: var(--gold); }}

/* Centred in the right half, whatever the window height. It scrolls inside itself on a short screen. */
.st-key-login_card {{ position: fixed; top: 50%; left: 75%; transform: translate(-50%, -50%);
  width: min(440px, calc(50vw - 48px)) !important; max-height: calc(100vh - 32px); overflow-y: auto;
  background: var(--surface); border: 1px solid var(--line); border-radius: 16px;
  box-shadow: 0 12px 40px rgba(19, 39, 30, 0.12); padding: var(--s4) 40px !important; gap: 12px !important; }}
.st-key-login_card [data-testid="stMarkdownContainer"] {{ margin-bottom: 0; }}
.login-title {{ font-family: 'Fraunces', Georgia, serif; font-size: 1.9rem; font-weight: 600; color: var(--green); }}
.login-sub {{ color: var(--ink-soft); margin-top: 4px; }}
.login-step {{ font-size: 0.75rem; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase;
  color: var(--ink-soft); margin-top: var(--s2); }}
.login-note {{ font-size: 0.8rem; color: var(--ink-soft); text-align: center; margin-top: var(--s1);
  padding-top: var(--s2); border-top: 1px solid var(--line); }}

/* The three roles: one button each, the chosen one filled in. */
.st-key-login_roles {{ display: grid !important; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px !important; }}
.st-key-login_roles > div, .st-key-login_roles .stButton {{ width: 100% !important; min-width: 0; }}
[class*="st-key-login_role_"] button {{ width: 100%; min-height: 76px; padding: 8px 2px !important; }}
[class*="st-key-login_role_"] button > div {{ overflow: visible; }}
[class*="st-key-login_role_"] button > div > span {{ flex-direction: column !important; gap: 4px; align-items: center !important; }}
[class*="st-key-login_role_"] button p {{ font-size: 0.86rem; font-weight: 600; white-space: nowrap; }}
[class*="st-key-login_role_"] button [data-testid="stIconMaterial"] {{ font-size: 24px; margin: 0; color: var(--gold); }}
.st-key-login_card .stTextInput {{ margin-bottom: 0; }}
.login-role-note {{ color: var(--ink-soft); font-size: 0.9rem; }}
.st-key-login_samples {{ gap: 0 8px !important; flex-wrap: wrap !important; }}
.st-key-login_samples button {{ min-height: 32px; padding: 0 4px; text-decoration: underline; border: none; }}

/* Phones: the brand panel becomes a short header band above the card, both full width. */
@media (max-width: {style.PHONE_MAX}px) {{
  .block-container {{ padding: 0 16px 32px !important; }}
  .login-left {{ position: static; inset: auto; margin: 0 -16px; padding: 24px 20px 20px; }}
  .login-left .point {{ display: none; }}  /* a short band: the logo and one line are enough on a phone */
  .login-left .logo span {{ font-size: 1.8rem; }}
  .login-left .logo svg {{ width: 30px; height: 30px; }}
  .login-left .tagline {{ font-size: 1rem; margin: 16px 0 24px; }}
  .login-left .point {{ margin-bottom: 14px; font-size: 0.95rem; }}
  .st-key-login_card {{ position: static; transform: none; width: 100% !important; max-height: none;
    margin: 24px 0 0; padding: 28px 20px !important; }}
  .login-title {{ font-size: 1.6rem; }}
}}

/* Sign-in buttons: full width, provider icon on the left. */
[class*="st-key-sign_in_"] button {{ width: 100%; min-height: 44px; gap: 10px; font-weight: 600; }}
[class*="st-key-sign_in_"] button::before {{ content: ""; width: 18px; height: 18px; flex: none;
  background: center / contain no-repeat; }}
.st-key-sign_in_google button::before {{ background-image: {icons.GOOGLE_URL}; }}
.st-key-sign_in_microsoft button::before {{ background-image: {icons.MICROSOFT_URL}; }}
</style>
"""


def _choose(role):
    if st.session_state.get("login_role") != role:
        st.session_state.login_role = role
        st.session_state.login_email = st.session_state.login_broker_id = ""
        st.session_state.pop("login_error", None)


def _fill_in(email, broker_id):
    st.session_state.login_email = email
    st.session_state.login_broker_id = broker_id
    st.session_state.pop("login_error", None)


def _sign_in():
    try:
        user = employees.sign_in(st.session_state.get("login_role"), st.session_state.get("login_email"),
                                 st.session_state.get("login_broker_id"))
    except employees.SignInError as error:
        st.session_state.login_error = str(error)
    else:
        access.start_session(user)


def _left_panel():
    points = "".join(f'<div class="point"><span class="icon">{icon}</span><span>{text}</span></div>'
                     for icon, text in POINTS)
    style.html(
        f'<div class="login-left"><div class="logo">{icons.SPARKLE}<span>CBRE AI Teammate</span></div>'
        '<div class="tagline">The AI drafts, flags and cites. A person always approves.</div>'
        f'{points}</div>'
    )


def _form(role):
    style.html(f'<div class="login-role-note">{ROLE_NOTES[role][0]}</div>')
    st.text_input("Your email", key="login_email", placeholder="name@example.com")
    if role == ANALYST:
        st.text_input("Broker ID of the broker you work for", key="login_broker_id", placeholder="BRK-1001")
    if st.session_state.get("login_error"):
        st.error(st.session_state.login_error)
    for provider in ("Google", "Microsoft"):
        st.button(f"Continue with {provider}", key=f"sign_in_{provider.lower()}", on_click=_sign_in, width="stretch")
    people = employees.samples(role)
    if people:
        with st.container(key="login_samples", horizontal=True, vertical_alignment="center"):
            st.markdown('<div class="login-role-note">Fill in a sample person:</div>', unsafe_allow_html=True, width="content")
            for number, (name, email, broker_id) in enumerate(people):
                st.button(name, key=f"login_sample_{number}", type="tertiary", on_click=_fill_in, args=(email, broker_id))


def render():
    style.html(PAGE_CSS)
    _left_panel()
    with st.container(key="login_card"):
        style.html('<div class="login-title">Welcome back</div>'
                   '<div class="login-step">Prototype sign-in</div>'
                   '<div class="login-sub">First, choose how you work.</div>')
        if st.session_state.get("login_notice"):
            st.warning(st.session_state.login_notice)
        if not employees.anyone_with(ADMIN):  # a database from before the three roles
            st.warning("The sample data is from an older version, before the three roles. Brokers can still sign in. "
                       "To add the sample Administrator, analysts and employee directory, stop the app, run "
                       "`.venv/bin/python seed.py --reset` (it rebuilds the sample data and removes any changes you "
                       "made), then start it again.")
        chosen = st.session_state.get("login_role")
        with st.container(key="login_roles"):
            for role in LOGIN_ORDER:
                st.button(role, key=f"login_role_{role.lower()}", icon=ROLE_NOTES[role][1], on_click=_choose, args=(role,),
                          type="primary" if role == chosen else "secondary", width="stretch")
        if chosen:
            _form(chosen)
        style.html('<div class="login-note">Prototype sign-in, not real security. No password is asked for or stored, '
                   'and Google and Microsoft are not contacted.</div>')
