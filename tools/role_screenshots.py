"""Check the three roles in a real browser and save screenshots.

Run:  .venv/bin/python tools/role_screenshots.py             (desktop, 1440 x 900, saved as roles_desktop_*.png)
      .venv/bin/python tools/role_screenshots.py phone       (390 x 844)
      .venv/bin/python tools/role_screenshots.py tablet      (820 x 1180)

Uses its own copy of the app, database and canned AI replies, like tools/screenshots.py. Fails on an error
box, sideways scrolling, a traceback, or (on a phone) a tap target under 44px or body text under 16px.
"""

import json
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import screenshots as tool  # noqa: E402
from screenshots import OUT, URL, box, check, fill_in_sign_in, no_error_box, overflow, small_targets, small_text, tall_shot  # noqa: E402

SIZES = {"desktop": (1440, 900), "tablet": (820, 1180), "phone": (390, 844)}


class Walk:
    def __init__(self, page, size):
        self.page, self.size, self.phone = page, size, size == "phone"

    def ready(self, where, name=None, height=None):
        """Check the page that is showing, then save a screenshot of it."""
        self.page.wait_for_timeout(1500)
        no_error_box(self.page, where)
        check(f"no sideways scrolling {where}", overflow(self.page) <= 1, f"{overflow(self.page)}px")
        if self.phone:
            small, tiny = small_targets(self.page), small_text(self.page)
            check(f"tap targets are at least 44px {where}", not small, small[:8])
            check(f"body text is at least 16px {where}", not tiny, tiny[:6])
        if name and height:
            tall_shot(self.page, f"roles_{self.size}_{name}", height)
        elif name:
            self.page.screenshot(path=str(OUT / f"roles_{self.size}_{name}.png"))

    def button(self, key):
        return self.page.locator(f".st-key-{key} button").first

    def nav(self, name):
        """The role's menu: the top bar, or the bottom bar on a phone."""
        prefix = "bnav" if self.phone else "nav"
        name = "home_link" if name == "home" and not self.phone else name
        self.button(f"{prefix}_{name}").click()

    def sign_out(self):
        if self.phone:
            self.button("nav_menu").click()
            self.button("menu_sign_out").click()
        else:
            self.button("sign_out").click()
        self.page.get_by_text("First, choose how you work.").wait_for()

    def sign_in(self, person, picture=None):
        self.page.get_by_text("First, choose how you work.").wait_for()
        fill_in_sign_in(self.page, person)
        if picture:
            self.ready(f"on the {person} login", picture)
        self.page.get_by_role("button", name="Continue with Google").click()

    def top_bar_fits(self, where):
        bar = box(self.page, ".st-key-topbar")
        items = self.page.evaluate("""() => [...document.querySelectorAll('.st-key-topbar button, .st-key-topbar .role-badge')]
            .map(e => e.getBoundingClientRect()).filter(r => r.width > 2 && r.height > 2)
            .map(r => [r.left, r.right]).sort((a, b) => a[0] - b[0])""")
        inside = all(left >= 0 and right <= bar["width"] + 1 for left, right in items)
        apart = all(items[i][1] <= items[i + 1][0] + 1 for i in range(len(items) - 1))
        check(f"the top bar fits and nothing overlaps {where}", inside and apart, "" if inside and apart else items)


def wrong_pair(walk):
    page = walk.page
    print("Login")
    walk.ready("on the first login page", "login_choose")
    fill_in_sign_in(page, "Analyst")
    page.get_by_label("Broker ID of the broker you work for").fill("BRK-1002")
    page.get_by_label("Broker ID of the broker you work for").press("Tab")
    page.wait_for_timeout(700)
    page.get_by_role("button", name="Continue with Google").click()
    page.get_by_text("do not match an active analyst").wait_for()
    walk.ready("with a wrong Broker ID", "login_wrong_pair")


def administrator(walk):
    page = walk.page
    print("Administrator")
    walk.sign_in("Administrator", "login_administrator")
    page.get_by_role("heading", name="CBRE Employee Directory").wait_for()
    walk.ready("on the directory", "admin_directory", 1500 if not walk.phone else 2000)
    walk.top_bar_fits("for the Administrator")
    add = box(page, ".st-key-emp_add button")
    check("Add employee is fully on the screen", add["x"] >= 0 and add["x"] + add["width"] <= page.viewport_size["width"], add)
    page.get_by_label("Search", exact=True).fill("riley")
    page.get_by_label("Search", exact=True).press("Enter")
    page.get_by_text("Showing 1 of 29 employees").wait_for()
    page.get_by_role("button", name="Manage", exact=True).first.click()
    page.get_by_role("button", name="Save access").wait_for()
    walk.ready("in Manage access", "admin_manage")
    page.get_by_role("button", name="Close").first.click()
    page.wait_for_timeout(800)
    walk.nav("add_employee")
    page.get_by_role("heading", name="Add employee").wait_for()
    page.get_by_label("Name", exact=True).fill("Screenshot Analyst (SAMPLE)")
    page.get_by_label("Email", exact=True).fill("screenshot.analyst@example.com")
    for label, option in (("Role", "Analyst"), ("Office", "Dallas"), ("Works for", "Avery Sample (BRK-1001)")):
        page.get_by_role("combobox", name=label).first.click()
        page.get_by_role("option", name=option, exact=True).click()
        page.wait_for_timeout(700)
    walk.ready("on Add employee", "admin_add_employee")
    page.get_by_role("button", name="Create account").click()
    page.get_by_text("Account created for Screenshot Analyst").wait_for()
    walk.nav("access_log")
    page.get_by_text("by Morgan Admin (SAMPLE)").first.wait_for()
    walk.ready("on the access log", "admin_access_log")
    walk.sign_out()


def broker(walk):
    page = walk.page
    print("Broker")
    walk.sign_in("Broker", "login_broker")
    page.get_by_text("Notifications", exact=True).wait_for()
    walk.ready("on the broker's Home", "broker_home", 2100 if not walk.phone else 3600)
    walk.top_bar_fits("for the broker")
    check("no AI button for a broker", page.locator(".st-key-fab").count() == 0)
    page.get_by_role("button", name="Fallowmere Industrial Park (SAMPLE").first.click()
    page.get_by_role("tab", name="Recommendations").wait_for()
    tabs = [tab.strip() for tab in page.locator('[data-testid="stTabs"] [role="tab"]').all_inner_texts()]
    check("a broker's deal has only OM and Recommendations", tabs == ["OM", "Recommendations"], tabs)
    check("the pencil is there", page.locator('[class*="st-key-rename_btn_header_"]').count() == 1)
    tool.wait_for_teammate(page)
    walk.ready("on the broker's deal", "broker_deal", 1500)
    page.get_by_role("tab", name="Recommendations").click()
    page.get_by_text("AI suggestions. A person decides.").wait_for()
    walk.ready("on the broker's Recommendations", "broker_recommendations")
    memo_pages(walk)
    walk.nav("connections")
    page.get_by_role("heading", name="Connections").wait_for()
    walk.ready("on the broker's Connections", "broker_connections")
    walk.sign_out()


def memo_pages(walk):
    page = walk.page
    walk.nav("memos")
    page.get_by_role("heading", name="Memos").wait_for()
    for title, notes in (("Daily memo, sample", "- Called Dana about the **rent roll**\n- Ask Riley to check unit 110"), ("Site walk prep", None)):
        page.get_by_role("button", name="New memo").click()
        page.get_by_label("Title", exact=True).wait_for()
        page.wait_for_timeout(700)
        page.get_by_label("Title", exact=True).fill(title)
        page.get_by_label("Notes", exact=True).fill(notes or "roof 2 bids due, marcus to send keys fri. ask riley re lease dates")
        page.get_by_label("Notes", exact=True).press("Tab")
        page.wait_for_timeout(900)
        if notes:
            page.get_by_role("button", name="Save memo").click()
            page.get_by_text("Memo saved.").wait_for()
            page.wait_for_timeout(700)
    page.get_by_role("button", name="Tidy my notes with AI").click()
    page.get_by_text("AI-drafted from your notes").wait_for()
    walk.ready("on Memos with an AI draft", "memos_ai_draft", 1500)
    walk.button("memo_accept").click()
    page.wait_for_timeout(900)
    check("Accept fills in the notes and saves nothing", "Action items" in page.get_by_label("Notes", exact=True).input_value()
          and page.get_by_role("button", name="Save memo").count() == 1)
    page.get_by_role("button", name="Save memo").click()
    page.get_by_text("Memo saved.").wait_for()
    walk.ready("on Memos", "memos", 1100)


def analyst(walk):
    page = walk.page
    print("Analyst")
    walk.sign_in("Analyst", "login_analyst")
    page.get_by_text("What needs you").wait_for()
    walk.ready("on the analyst's Home", "analyst_home", 2100 if not walk.phone else 3600)
    walk.top_bar_fits("for the analyst")
    check("another broker's deal is not shown", page.get_by_text("Larkmoor").count() == 0)
    walk.sign_out()


def links_and_switching(walk):
    page = walk.page
    print("Links and the role switch")
    page.goto(f"{URL}/?deal=1&tab=documents")
    walk.sign_in("Broker")
    page.get_by_role("heading", name="This is available to analysts").wait_for()
    walk.ready("on the polite page", "broker_polite_page")
    check("the link is taken out of the address bar", "deal=" not in page.url, page.url)
    walk.sign_out()
    walk.sign_in("Dual")
    page.get_by_text("Notifications", exact=True).wait_for()
    walk.ready("as a broker with two roles", "dual_broker")
    walk.top_bar_fits("with the role switcher")
    page.get_by_role("button", name="Larkmoor Office Court").first.click()
    page.get_by_role("tab", name="Recommendations").wait_for()
    walk.button("view_as_analyst").click()
    page.get_by_role("tab", name="Review").wait_for()
    check("switching on a deal brings all six tabs", page.locator('[data-testid="stTabs"] [role="tab"]').count() == 6)
    walk.ready("as an analyst with two roles", "dual_analyst_deal")
    walk.top_bar_fits("after switching")
    walk.button("view_as_broker").click()
    page.get_by_role("tab", name="Review").wait_for(state="detached")
    page.wait_for_timeout(2500)
    tabs = [tab.strip() for tab in page.locator('[data-testid="stTabs"] [role="tab"]').all_inner_texts()]
    check("switching back leaves two tabs", tabs == ["OM", "Recommendations"], tabs)
    walk.ready("after switching back", "dual_broker_deal")


def main():
    size = sys.argv[1] if len(sys.argv) > 1 else "desktop"
    OUT.mkdir(exist_ok=True)
    log_path = OUT / "streamlit_roles.log"
    app = tool.start_app(log_path)
    replies = OUT / "tmp" / "simulated_gemini.json"  # the app reads it at each request
    replies.write_text(json.dumps(json.loads(replies.read_text()) + [{"when": "TIDY A BROKER'S NOTES", "reply": {
        "bullets": ["2 roof bids are due", "Marcus is to send the keys on Friday", "SIMULATED: 99 is not in the notes"],
        "actions": ["Ask Riley about the lease dates"]}}]))
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome")
            width, height = SIZES[size]
            touch = size != "desktop"
            page = browser.new_page(viewport={"width": width, "height": height}, is_mobile=touch, has_touch=touch)
            page.set_default_timeout(20000)
            walk = Walk(page, size)
            page.goto(URL)
            page.get_by_text("First, choose how you work.").wait_for()
            wrong_pair(walk)
            for part in (administrator, broker, analyst, links_and_switching):
                part(walk)
            browser.close()
    finally:
        if app.poll() is None:
            app.terminate()
            app.wait(timeout=10)
    return tool.finish(log_path, app)


if __name__ == "__main__":
    sys.exit(main())
