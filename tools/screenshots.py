"""Open the real app in a headless browser, click through it, and save screenshots.

Run:  .venv/bin/python tools/screenshots.py            (uses the installed Google Chrome)
      .venv/bin/python tools/screenshots.py mobile     (phone, 390 x 844, saved as m_*.png)
      .venv/bin/python tools/screenshots.py tablet     (tablet, 820 x 1180, saved as t_*.png)
      .venv/bin/python tools/screenshots.py webkit     (Safari's engine, if Playwright has it installed)

It signs in as the sample analyst, who has every deal screen. The other roles are checked by
tools/role_screenshots.py.

It starts its own copy of the app on port 8765 with its own freshly seeded database and
uploads folder (inside screenshots/), so a running app and your real data are left alone.
It never sends anything to Gemini: no chat message, no rent roll, no recording. It fails
loudly if the app shows an error box or the Streamlit log contains a traceback.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "screenshots"
PORT = 8765
URL = f"http://localhost:{PORT}"
problems = []
FAKE_MICROPHONE = False  # set in main() for Chrome only


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {name}{': ' + str(detail) if detail != '' else ''}")
    if not ok:
        problems.append(name)


def start_app(log_path):
    """Seed a throwaway database, then start the app pointed at it."""
    work = OUT / "tmp"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    # Canned AI replies, so AI screens can be shown without a real request (the app labels this SIMULATED AI).
    replies = work / "simulated_gemini.json"
    replies.write_text(json.dumps([{"when": "WHAT THE BROKER WROTE", "reply": {
        "interpretation": "Unit 110's monthly rent should be 2,400; the rest was a one-off fit-out charge.",
        "changes": [{"unit": "110", "field": "monthly_rent", "new_value": "2400"},
                    {"unit": "999", "field": "monthly_rent", "new_value": "2400"}],
        "questions": []}},
        {"when": "MEETING PREP BRIEF", "reply": {"brief": (
            "- 12 units, 154,600 SF, average rent $8.84 per SF.\n"
            "- Unit 110 is flagged: rent/SF $20.33 is more than 2x the average of the other units. Confirm it first.\n"
            "- Net operating income is $1,244,311.44 as stated in the T-12.")}},
        {"when": "OFFERING MEMORANDUM TEXT", "reply": {
            "offering": "Simulated draft for the screenshots. A fully leased industrial park of 12 units and 154,600 SF, offered with "
                        "staggered leases and NNN terms that keep operating costs with the tenants.",
            "upside": ["SIMULATED: leases end in different years", "SIMULATED: NNN leases pass costs through"],
            "location_building": ["SIMULATED: three buildings on one site", "SIMULATED: small-bay units"],
            "rare": ["SIMULATED: fully leased small-bay industrial is hard to find"], "location": None}},
        # The AI Teammate's own steps. Email 4 is the sample "Quillhaven property details" email.
        {"when": "PROPERTY FACTS FROM EMAILS", "reply": {"facts": [
            {"slot_id": "property.address", "value": "220 Fictional Commerce Drive", "quote": "220 Fictional Commerce Drive", "email_id": 4},
            {"slot_id": "property.city_state", "value": "Eastwick Bend, OH", "quote": "Eastwick Bend, OH", "email_id": 4},
            {"slot_id": "property.buildings", "value": "2", "quote": "2 buildings", "email_id": 4},
            {"slot_id": "property.land_size", "value": "3.4 acres", "quote": "3.4 acres", "email_id": 4},
            {"slot_id": "property.year_built", "value": "2001 / 2018",
             "quote": "built in 2001 and the roofs were replaced in 2018", "email_id": 4}]}},
        # Deal chat questions (the all-deals chat has no canned reply on purpose: it shows the friendly notice).
        {"when": "You answer questions about one commercial real estate deal", "reply": {
            "answer": "Unit 110 is the flagged unit: its rent per SF is more than twice the average of the other units, "
                      "so it needs a person to confirm it. (SIMULATED answer for the screenshots.)",
            "found_in_deal": True, "sources": ["rent_roll.xlsx"]}},
        {"when": "CASH FLOW ASSUMPTIONS", "reply": {"assumptions": [
            {"key": "market_rent_psf", "value": 9.25, "why": "Simulated: near the in-place average."},
            {"key": "escalation_pct", "value": 3, "why": "Simulated."}]}}]))
    env = dict(os.environ, CBRE_DB_PATH=str(work / "screenshots.db"), CBRE_UPLOAD_DIR=str(work / "uploads"),
               CBRE_SIMULATED_GEMINI=str(replies),
               # The AI Teammate runs on its own, with canned replies; research would call real web services.
               OM_AUTOPILOT="on", OM_AUTOPILOT_STEPS="record,emails,text,assumptions,photos,approve",
               # The checks send many simulated AI requests quickly; the app's rate limits would stop them.
               AI_DAILY_LIMIT="100000", AI_SESSION_HOURLY_LIMIT="100000")
    subprocess.run([sys.executable, "seed.py", "--reset"], cwd=ROOT, env=env, check=True, stdout=subprocess.DEVNULL)
    log = open(log_path, "w")
    process = subprocess.Popen(
        [sys.executable, "-m", "streamlit", "run", "streamlit_app.py", "--server.headless", "true",
         "--server.port", str(PORT)], cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
    for _ in range(40):
        try:
            if urllib.request.urlopen(f"{URL}/_stcore/health", timeout=1).read() == b"ok":
                return process
        except OSError:
            time.sleep(0.5)
    process.terminate()
    raise RuntimeError("The app did not start. See " + str(log_path))


def no_error_box(page, where):
    errors = page.locator('[data-testid="stException"]')
    text = errors.first.inner_text()[:200] if errors.count() else ""
    check(f"no error box {where}", errors.count() == 0, text)


def css(page, selector, prop):
    return page.evaluate(
        "([s, p]) => { const e = document.querySelector(s); return e ? getComputedStyle(e)[p] : null; }",
        [selector, prop])


def box(page, selector):
    return page.locator(selector).first.bounding_box()


def tall_shot(page, name, height=2300):
    """A screenshot of the whole page. The app scrolls inside itself, so the window is made tall first."""
    size = page.viewport_size
    page.set_viewport_size({"width": size["width"], "height": height})
    page.wait_for_timeout(700)
    page.screenshot(path=str(OUT / f"{name}.png"))
    page.set_viewport_size(size)
    page.wait_for_timeout(400)


def add_sample_drafts():
    """Insert a made-up draft into the script's own database (never the real one)."""
    import sqlite3
    conn = sqlite3.connect(OUT / "tmp" / "screenshots.db")
    conn.execute("INSERT INTO drafts (deal_id, text) VALUES (1, ?)", (
        "Fallowmere Industrial Park has 12 units totalling 154,600 SF, with average rent of $8.84 per SF. "
        "On these figures the property is worth about $19,000,000 at a 6.5% cap rate.\n\n"
        "Flagged units (110) need confirmation before these figures are used.",))
    conn.commit()
    conn.close()


def add_simulated_research(nothing_found=False):
    """Run the real connections code on the script's own database, with every source simulated
    (tests/connection_fakes.py) and made-up keys. Nothing is sent anywhere."""
    sys.path.insert(0, str(ROOT))
    from unittest import mock
    from services import connections
    from services.connections import base
    from tests import connection_fakes, research_fakes
    db_path = OUT / "tmp" / "screenshots.db"
    with mock.patch.object(base, "load_dotenv"), mock.patch.dict(os.environ, connection_fakes.TEST_KEYS):
        if nothing_found:
            adapters = [connections.TavilyAdapter(search_fn=research_fakes.fake_search({}), client=research_fakes.fake_gemini())]
        else:
            connections.set_enabled("demo_costar", True, db_path)
            adapters = connection_fakes.adapters()
        deal = {"id": 1, "property_type": "Industrial", "submarket": "Alliance, Fort Worth, TX"}
        import sqlite3
        conn = sqlite3.connect(db_path)
        conn.execute("DELETE FROM research_findings")
        conn.commit()
        conn.close()
        connections.run_research(deal, db_path, adapters=adapters, force=True)


def add_simulated_recommendations():
    """Run the real recommendations code with a simulated Gemini reply on the script's own database."""
    import json
    import sqlite3
    from types import SimpleNamespace
    from services import connections, recommendations
    db_path = OUT / "tmp" / "screenshots.db"
    conn = sqlite3.connect(db_path)
    ids = {(c, t): i for i, c, t in conn.execute("SELECT id, connection_id, topic FROM research_findings WHERE simulated = 0")}
    conn.close()
    reply = {"recommendations": [
        {"title": "Check the labour supply for tenants who are hiring", "why": "Local unemployment was 4.4% (FRED, 2026-08-01).",
         "next_step": "Ask leasing teams whether tenants expect hiring trouble.", "finding_ids": [ids[("fred", "Employment and demand")]]},
        {"title": "Show both vacancy figures when pricing", "why": "Two reports put Q2 2026 vacancy at 6.2% and 7.5%.",
         "next_step": "Quote both reports side by side rather than one number.", "finding_ids": [ids[("web_search_tavily", "Vacancy")]]},
        {"title": "Raise rents", "why": "Rents will rise 9% next year.", "next_step": "Raise rents.", "finding_ids": [ids[("fred", "Employment and demand")]]}]}
    client = SimpleNamespace(models=SimpleNamespace(generate_content=lambda **k: SimpleNamespace(text=json.dumps(reply))))
    names = {a.id: a.name for a in connections.all_adapters()}
    kept, removed = recommendations.generate_ai(1, names, client=client, db_path=db_path)
    return kept, removed


SAMPLE_PEOPLE = {"Administrator": ("morgan.admin@example.com", None), "Broker": ("demo.broker@example.com", None),
                 "Analyst": ("riley.analyst@example.com", "BRK-1001"), "Dual": ("jules.dual@example.com", None)}


def fill_in_sign_in(page, person="Analyst"):
    """Choose the role and type the sample person's details. The analyst has every screen these checks use."""
    email, broker_id = SAMPLE_PEOPLE[person]
    role = "Broker" if person == "Dual" else person
    page.locator(f".st-key-login_role_{role.lower()} button").click()
    page.get_by_label("Your email").wait_for()
    page.wait_for_timeout(1200)  # choosing another role empties the form first
    page.get_by_label("Your email").fill(email)
    page.get_by_label("Your email").press("Tab")
    if broker_id:
        page.get_by_label("Broker ID of the broker you work for").fill(broker_id)
        page.get_by_label("Broker ID of the broker you work for").press("Tab")
    page.wait_for_timeout(900)


def sign_in_again(page):
    """Sign in (which lands on Home) and go on to All deals, where the later steps start."""
    page.get_by_text("Welcome back").wait_for()
    fill_in_sign_in(page)
    page.get_by_role("button", name="Continue with Google").click()
    page.get_by_text("Your projects").wait_for()
    page.locator(".st-key-nav_all_deals button").click()
    page.get_by_text("Needs your attention").wait_for()
    page.wait_for_timeout(800)


def add_extra_projects():
    """Add made-up deals to the script's own database (never the real one), so the project strip has to
    scroll and shows every colour whatever earlier steps did to the sample deals."""
    import sqlite3
    sys.path.insert(0, str(ROOT))
    import seed
    conn = sqlite3.connect(OUT / "tmp" / "screenshots.db")
    with conn:
        deal = seed.add_deal(conn, "Larkspur Flex Yards (SCREENSHOT TEST - fictional)", "Flex", "Testville", "Needs Review")
        doc = seed.add_document(conn, deal, "larkspur_rent_roll.xlsx", "Rent roll", "Read", "Rent roll")
        seed.add_units(conn, deal, doc, seed.brindlewick_units())
        conn.execute("INSERT INTO drafts (deal_id, text) VALUES (?, 'Screenshot test draft.')", (deal,))
        # Orange: documents and units, no flags yet resolved-or-drafted beyond that (4 of 7 steps).
        deal = seed.add_deal(conn, "Pellam Industrial Annex (SCREENSHOT TEST - fictional)", "Industrial", "Testville", "Needs Review")
        seed.add_units(conn, deal, seed.add_document(conn, deal, "pellam_rent_roll.xlsx", "Rent roll", "Read", "Rent roll"),
                       seed.brindlewick_units())
        # Green: every step done.
        deal = seed.add_deal(conn, "Fenwick Retail Corner (SCREENSHOT TEST - fictional)", "Retail", "Testville", "Approved")
        seed.add_units(conn, deal, seed.add_document(conn, deal, "fenwick_rent_roll.xlsx", "Rent roll", "Read", "Rent roll"),
                       seed.brindlewick_units())
        seed.add_finished_steps(conn, deal)
        for name, kind in (("Tamsin Court Retail (SCREENSHOT TEST - fictional)", "Retail"),
                           ("Orrin Logistics Hub (SCREENSHOT TEST - fictional)", "Industrial"),
                           ("Wren Office Commons (SCREENSHOT TEST - fictional)", "Office")):
            seed.add_document(conn, seed.add_deal(conn, name, kind, "Testville", "New"), "rent_roll.xlsx",
                              "Rent roll", "Received", None)
    conn.close()


def check_home(page, suffix, width):
    print("Home")
    no_error_box(page, "on Home")
    heading = page.locator(".home-greeting").inner_text()
    check("greets Riley by time of day", re.fullmatch(r"Good (morning|afternoon|evening), Riley", heading) is not None, heading)
    summary = page.locator(".home-summary").inner_text()
    needs_now = page.locator('[class*="st-key-feeditem_"]').count() and int(page.evaluate(
        "(() => { const g = [...document.querySelectorAll('.feed-group')].find(e => e.textContent.startsWith('Needs you now'));"
        " return g ? g.querySelector('span').textContent : '0'; })()"))
    check("summary counts the Needs you now group", summary.startswith(f"{needs_now} thing"), (summary, needs_now))
    page.mouse.move(5, 500)  # off the cards, so none is lifted by hover
    page.wait_for_timeout(300)
    cards = page.locator('[class*="st-key-proj_card_"]')
    check("one project card per deal", cards.count() == 3, cards.count())
    tops = {round(c.bounding_box()["y"]) for c in cards.all()}
    check("cards sit in one row", len(tops) == 1, tops)
    check("cards are 288px wide", all(abs(c.bounding_box()["width"] - 288) < 1 for c in cards.all()))
    colours = [page.locator(f'.st-key-proj_card_{c}_{i}').count() for c, i in (("orange", 1), ("red", 2), ("green", 3))]
    check("Fallowmere orange, Quillhaven red, Brindlewick green", colours == [1, 1, 1], colours)
    fills = {c: css(page, f".progress-fill.{c}", "backgroundColor") for c in ("red", "orange", "green")}
    check("bar colours are red, orange and green", fills == {"red": "rgb(200, 56, 44)", "orange": "rgb(221, 122, 31)",
                                                            "green": "rgb(48, 101, 79)"}, fills)
    check("pictures loaded", all(page.evaluate("img => img.complete && img.naturalWidth > 0", img.element_handle())
                                 for img in page.locator(".proj-pic img").all()))
    check("legend is shown", page.locator(".legend-item").count() == 4)
    check("snaps to cards", css(page, ".st-key-project_strip", "scrollSnapType").startswith("x"),
          css(page, ".st-key-project_strip", "scrollSnapType"))
    first = page.locator('[class*="st-key-proj_card_"]').first
    first.hover()
    page.wait_for_timeout(300)
    check("hover lifts the card", css(page, '[class*="st-key-proj_card_"]', "transform") != "none")
    page.mouse.move(5, 400)
    page.keyboard.press("Tab")
    shot = lambda name: page.screenshot(path=str(OUT / f"{name}{suffix}.png"))
    page.wait_for_timeout(300)
    shot("h1_home_top")
    page.mouse.move(700, 600)
    page.mouse.wheel(0, 900)
    page.wait_for_timeout(700)
    shot("h1c_home_scrolled")
    rail_top = box(page, ".st-key-home_rail")["y"]
    check("the right rail stays in view while the feed scrolls", rail_top >= 0, rail_top)
    page.mouse.wheel(0, -900)
    page.wait_for_timeout(500)
    tall_shot(page, f"h1b_home_full{suffix}", height=1400)
    page.locator('[class*="st-key-open_project_2"] button').click()
    page.locator(".deal-title").wait_for()
    check("clicking a card opens that deal", "Quillhaven" in page.locator(".deal-title").inner_text())
    page.wait_for_timeout(800)
    page.screenshot(path=str(OUT / f"h4_deal_header_with_picture{suffix}.png"), clip={"x": 0, "y": 0, "width": width, "height": 330})
    check("the deal page shows the picture and Change photo", page.locator(".deal-thumb").count() == 1
          and page.get_by_text("Change photo").count() == 1, (page.locator(".deal-thumb").count(),
                                                             page.get_by_text("Change photo").count()))
    page.locator(".st-key-nav_home button").click()
    page.get_by_text("Your projects").wait_for()
    check("the logo goes to Home", page.locator(".home-greeting").count() == 1)


def check_feed(page, suffix):
    print("Home feed")
    tall_shot(page, f"h5_feed_full{suffix}", height=3000)
    for kind in ("flag", "waiting", "meeting", "email"):
        check(f"a {kind} card is in the feed", page.locator(f'[class*="st-key-feeditem_{kind}_"]').count() > 0)
    samples = page.locator('[class*="st-key-feeditem_meeting_"] .chip.sample, [class*="st-key-feeditem_email_"] .chip.sample')
    check("every sample meeting and email carries a Sample chip", samples.count() == page.locator(
        '[class*="st-key-feeditem_meeting_"], [class*="st-key-feeditem_email_"]').count(), samples.count())
    check("the flag card has a red edge", css(page, '[class*="st-key-feeditem_flag_"]', "borderLeftColor") == "rgb(200, 56, 44)")
    bell = page.locator(".st-key-nav_bell button p").first.inner_text()
    check("the bell shows the unread count", bell.strip().isdigit() and int(bell.strip()) > 0, bell)
    # A Fallowmere meeting: the canned brief quotes Fallowmere's numbers, so every number checks out.
    brief_button = page.locator('[class*="st-key-feeditem_meeting_"]', has_text="Fallowmere").locator(
        '[class*="st-key-feedbtn_prep_brief_"] button').first
    brief_button.scroll_into_view_if_needed()
    brief_button.click()
    page.locator(".brief").first.wait_for()
    page.wait_for_timeout(800)
    check("the prep brief is labelled AI-drafted and checked", "AI-drafted" in page.locator(".brief").first.inner_text()
          and "Every number was found" in page.locator(".brief").first.inner_text())
    page.locator(".brief").first.scroll_into_view_if_needed()
    page.wait_for_timeout(400)
    page.screenshot(path=str(OUT / f"h6_prep_brief{suffix}.png"))
    page.locator(".st-key-feed_filter button", has_text="Flags").click()
    page.wait_for_timeout(1200)
    cards = page.locator('[class*="st-key-feeditem_"]')
    check("the Flags filter shows only flags", cards.count() > 0 and cards.count() == page.locator(
        '[class*="st-key-feeditem_flag_"]').count(), cards.count())
    page.locator(".st-key-feed_head").scroll_into_view_if_needed()
    page.wait_for_timeout(400)
    page.screenshot(path=str(OUT / f"h7_feed_filtered_flags{suffix}.png"))
    page.locator(".st-key-feed_filter button", has_text="All").click()
    page.wait_for_timeout(1000)
    email_menu = page.locator('[class*="st-key-more_email_"] button').first
    email_menu.scroll_into_view_if_needed()
    email_menu.click()
    page.get_by_role("button", name="Snooze 1 day").wait_for()
    page.wait_for_timeout(400)
    page.screenshot(path=str(OUT / f"h8_feed_item_menu{suffix}.png"))
    page.keyboard.press("Escape")
    page.wait_for_timeout(400)
    no_error_box(page, "on the feed")
    page.mouse.wheel(0, -20000)  # back to the top for the next steps
    page.wait_for_timeout(400)


def open_om_tab(page, deal_name):
    page.locator(".st-key-nav_all_deals button").click()
    page.get_by_text("Needs your attention").wait_for()
    page.locator('[class*="st-key-deal_card_"]', has_text=deal_name).locator("button").first.click()
    page.locator(".deal-title").wait_for()
    page.get_by_role("tab", name="OM", exact=True).click()
    page.locator(".st-key-om_bar").wait_for()
    wait_for_teammate(page)


def wait_for_teammate(page, timeout=180):
    """Wait until the AI Teammate and the slide redraw are done (the page reloads itself when they finish)."""
    import time
    end = time.time() + timeout
    page.wait_for_timeout(2500)
    while time.time() < end and page.locator(".om-live.working").count():
        page.wait_for_timeout(1000)
    page.wait_for_timeout(2500)


def om_view(page, view):
    page.locator(".st-key-om_view button", has_text=view).first.click()
    page.wait_for_timeout(1200)
    no_error_box(page, f"on the OM {view} view")


def check_om(page, suffix):
    print("OM Builder")
    check("Home cards show an OM badge", page.locator('[class*="st-key-proj_card_"] .om-badge').count() == 3)
    open_om_tab(page, "Quillhaven")
    no_error_box(page, "on the OM tab")
    check("the AI Teammate filled the address from an email on its own",
          "Street address from an email" in page.locator(".om-live").inner_text(), page.locator(".om-live").inner_text()[:120])
    check("Slides is the first view: the slide list and the editor for slide 1",
          page.locator('[class*="st-key-om_slide_btn_"]').count() == 18
          and page.locator(".slide-need").first.inner_text().startswith("Slide 1 - Cover"),
          (page.locator('[class*="st-key-om_slide_btn_"]').count(), page.locator(".slide-need").first.inner_text()[:60]))
    bulk = page.locator('[data-testid="stExpander"] details', has_text="Upload many photos at once (AI places them)")
    check("the many-photos upload is folded away", bulk.count() == 1 and bulk.get_attribute("open") is None)
    tall_shot(page, f"o0_om_slides_live{suffix}", height=2400)
    check("a barely started OM is still under 30%", int(page.locator(".om-percent").inner_text().strip().rstrip("%")) < 30)
    om_view(page, "Checklist")
    check("the deal header shows the OM badge", page.locator(".deal-pills .om-badge").count() == 1)
    check("the interview asks one question at a time", page.locator(".om-q-count").inner_text().lower().startswith("question 1 of"))
    tall_shot(page, f"o1_om_checklist{suffix}", height=2400)
    # Answer a question in the interview, then approve its section.
    while page.locator('[class*="st-key-om_answer_"] textarea').count() == 0:
        page.locator(".st-key-om_q_next button").click()
        page.wait_for_timeout(700)
    box_ = page.locator('[class*="st-key-om_answer_"] textarea').first
    key = page.locator('[class*="st-key-om_answer_"]').first.get_attribute("class")
    answer = "Springfield, IL" if "city_state" in key else "7 Example Court (sample)" if "address" in key else "Sample answer for the screenshot check, written long enough to pass the length rules that some OM items have."
    before = page.locator(".om-percent").inner_text().strip()
    box_.fill(answer)
    box_.press("Tab")
    page.wait_for_timeout(500)
    page.locator(".st-key-om_q_save button").click()
    page.wait_for_timeout(1500)
    check("a typed answer waits for approval", page.locator('[class*="st-key-om_wait_"]').count() >= 1)
    page.locator('[class*="st-key-om_wait_"] button', has_text="Approve").first.click()
    page.wait_for_timeout(1500)
    after = page.locator(".om-percent").inner_text().strip()
    check("approving raises the OM %", after != before, (before, after))
    no_error_box(page, "after answering and approving")
    om_view(page, "Client")
    message = page.locator('[data-testid="stCode"]').inner_text()
    check("Ask the client builds one grouped message", message.startswith("Hi there,") and "Photos" in message, message[:80])
    page.screenshot(path=str(OUT / f"o2_om_client{suffix}.png"), full_page=False)
    om_view(page, "Whole deck")
    check("the Whole deck view shows every page", page.locator('[data-testid="stImage"] img').count() >= 18,
          page.locator('[data-testid="stImage"] img').count())

    open_om_tab(page, "Fallowmere")
    om_view(page, "Checklist")
    check("the AI Teammate drafted the text on its own", page.get_by_text("AI draft · check it").count() >= 1)
    check("Fallowmere is about half done", 50 <= int(page.locator(".om-percent").inner_text().strip().rstrip("%")) <= 60)
    page.get_by_role("button", name="Draft all text").click()
    page.get_by_text("Drafted:").wait_for(timeout=30000)
    check("Draft all text saves AI drafts that wait for approval", page.get_by_text("AI draft · check it").count() >= 1)
    tall_shot(page, f"o3_om_after_draft{suffix}", height=2400)
    om_view(page, "Pricing")
    page.locator(".st-key-om_price_text input").fill("15,460,000")
    page.locator(".st-key-om_price_text input").press("Tab")
    page.wait_for_timeout(500)
    page.locator(".st-key-om_price_save button").click()
    page.wait_for_timeout(1500)
    check("the broker's price is saved", page.get_by_text("$15,460,000").count() >= 1)
    tall_shot(page, f"o4_om_pricing{suffix}", height=1800)
    om_view(page, "Whole deck")
    wait_for_teammate(page)
    for _ in range(45):  # the redraw runs in the background; the page reloads itself when it is done
        if page.get_by_text("Up to date with every change").count():
            break
        page.wait_for_timeout(2000)
    check("the deck redraws itself with the new price", page.get_by_text("Up to date with every change").count() == 1
          and page.locator('[data-testid="stImage"] img').count() >= 18)
    check("every update is listed", page.get_by_text("Every update").count() == 1)
    page.screenshot(path=str(OUT / f"o5_om_slides{suffix}.png"))

    open_om_tab(page, "Brindlewick")
    check("the finished sample OM is 100%", page.locator(".om-percent").inner_text().strip() == "100%")
    check("client-ready export is unlocked at 100%", page.locator(".st-key-om_export_final button").first.is_enabled())
    page.locator(".st-key-om_export_final button").first.click()
    page.locator(".st-key-om_dl_pdf button").wait_for(timeout=120000)
    check("a client-ready export offers the PowerPoint and the PDF",
          page.locator(".st-key-om_dl_pptx button").count() == 1 and page.locator(".st-key-om_dl_pdf button").count() == 1)
    no_error_box(page, "after exporting")
    page.screenshot(path=str(OUT / f"o6_om_export{suffix}.png"))

    page.get_by_role("button", name="Riley Analyst").first.click()
    page.get_by_text("OM contact profile").wait_for()
    no_error_box(page, "on Settings")
    check("Settings shows the profile title", page.locator(".st-key-settings_title input").input_value() == "Senior Vice President (sample)")
    page.screenshot(path=str(OUT / f"o7_settings{suffix}.png"))
    page.locator(".st-key-nav_home button").click()
    page.get_by_text("Your projects").wait_for()
    page.wait_for_timeout(800)


def clear_everything_waiting():
    """In the script's own database only: resolve and clear everything, so Home has nothing to show."""
    import sqlite3
    conn = sqlite3.connect(OUT / "tmp" / "screenshots.db")
    with conn:
        conn.execute("UPDATE flags SET status = 'confirmed' WHERE status = 'open'")
        conn.execute("UPDATE deals SET status = 'Approved'")
        conn.execute("UPDATE documents SET status = 'Read' WHERE status IN ('Received', 'Needs password')")
        conn.execute("UPDATE drafts SET status = 'Approved'")
        conn.execute("UPDATE research_findings SET status = 'dismissed' WHERE status = 'new'")
        conn.execute("UPDATE emails SET status = 'dismissed'")
        conn.execute("DELETE FROM meetings")
    conn.close()
    # Unfinished OMs stay in the feed (correctly); dismiss what is left, as a person could from the menu.
    sys.path.insert(0, str(ROOT))
    from datetime import datetime
    from unittest import mock
    import db
    from app import queries
    from services import feed, notifications
    path = OUT / "tmp" / "screenshots.db"
    with mock.patch.object(db, "DB_PATH", path):
        for item in feed.build(queries.feed_rows(), datetime.now()):
            if item.can_hide:
                notifications.dismiss(item.key, datetime.now(), path)


def check_empty_feed(page, suffix):
    print("Home with nothing waiting")
    clear_everything_waiting()
    page.locator(".st-key-nav_all_deals button").click()
    page.get_by_text("Needs your attention", exact=False).or_(page.get_by_text("Other deals")).first.wait_for()
    page.locator(".st-key-nav_home_link button").click()
    page.get_by_text("You're all caught up").wait_for()
    page.wait_for_timeout(800)
    check("the empty state says you're all caught up", page.locator(".caught-up").count() == 1)
    check("the summary says nothing needs you", page.locator(".home-summary").inner_text() == "Nothing needs you right now.")
    check("the bell shows 0", page.locator(".st-key-nav_bell button p").first.inner_text().strip() == "0")
    page.locator(".caught-up").scroll_into_view_if_needed()
    page.wait_for_timeout(400)
    page.screenshot(path=str(OUT / f"h9_feed_empty{suffix}.png"))
    no_error_box(page, "on the empty feed")


def check_home_scrolling(page, suffix):
    print("Home with more projects than fit")
    add_extra_projects()
    page.locator(".st-key-nav_home_link button").click()
    page.get_by_text("Your projects").wait_for()
    page.reload()
    page.get_by_text("Welcome back").wait_for()
    fill_in_sign_in(page)
    page.get_by_role("button", name="Continue with Google").click()
    page.get_by_text("Your projects").wait_for()
    page.wait_for_timeout(1200)
    no_error_box(page, "on Home with more projects")
    colours = {c: page.locator(f'[class*="st-key-proj_card_{c}_"]').count() for c in ("red", "orange", "yellow", "green")}
    check("all four colours appear", all(colours.values()), colours)
    strip = ".st-key-project_strip"
    sizes = page.evaluate(f"(() => {{ const s = document.querySelector('{strip}'); return [s.scrollWidth, s.clientWidth]; }})()")
    check("the strip is wider than the page and scrolls inside itself", sizes[0] > sizes[1], sizes)
    check("the page itself does not scroll sideways",
          page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"))
    shot = lambda name: page.screenshot(path=str(OUT / f"{name}{suffix}.png"))
    shot("h2_home_four_colours")
    page.locator('[data-strip-scroll="1"]').click()
    page.wait_for_timeout(900)
    moved = page.evaluate(f"document.querySelector('{strip}').scrollLeft")
    check("the right arrow scrolls the strip", moved > 0, moved)
    shot("h3_home_scrolled_right")
    page.locator('[data-strip-scroll="-1"]').click()
    page.wait_for_timeout(900)
    check("the left arrow scrolls back", page.evaluate(f"document.querySelector('{strip}').scrollLeft") < moved)
    page.locator(strip).hover()
    page.mouse.wheel(600, 0)
    page.wait_for_timeout(900)
    left = page.evaluate(f"document.querySelector('{strip}').scrollLeft")
    check("a sideways trackpad scroll moves the strip", left > 0, left)


def run(page, suffix):
    shot = lambda name: page.screenshot(path=str(OUT / f"{name}{suffix}.png"))
    width, height = page.viewport_size["width"], page.viewport_size["height"]

    page.goto(URL)
    page.get_by_text("Welcome back").wait_for()
    page.wait_for_timeout(1200)
    print("Login page")
    no_error_box(page, "on the login page")
    check("the three roles come first", [b.strip().split("\n")[-1] for b in
          page.locator('[class*="st-key-login_role_"] button').all_inner_texts()] == ["Administrator", "Broker", "Analyst"])
    fill_in_sign_in(page)
    left, card = box(page, ".login-left"), box(page, ".st-key-login_card")
    check("left half is a dark green panel", css(page, ".login-left", "backgroundColor") == "rgb(19, 39, 30)"
          and left["x"] == 0 and abs(left["width"] - width / 2) < 2 and abs(left["height"] - height) < 2, left)
    check("card is on the right, at most 440px wide, with a shadow", card["x"] > width / 2 and card["width"] <= 441
          and css(page, ".st-key-login_card", "boxShadow") != "none", card)
    check("card is centred in the right half", abs((card["x"] + card["width"] / 2) - width * 0.75) < 24, card["x"])
    check("card fits on the screen", card["y"] >= 0 and card["y"] + card["height"] <= height, card)
    google = page.get_by_role("button", name="Continue with Google")
    check("both sign-in buttons work straight away", google.is_enabled()
          and page.get_by_role("button", name="Continue with Microsoft").is_enabled())
    check("sign-in buttons are full width", abs(google.bounding_box()["width"] - (card["width"] - 82)) < 6, google.bounding_box()["width"])
    card_text = page.locator(".st-key-login_card").inner_text()
    check("card says it is a prototype sign-in", all(part in card_text for part in
          ("Welcome back", "First, choose how you work.", "No password is asked for or stored"))
          and "prototype sign-in" in card_text.lower())
    shot("0_login")
    google.click()
    page.get_by_text("Your projects").wait_for()
    page.wait_for_timeout(1500)
    check_home(page, suffix, width)
    check_feed(page, suffix)
    check_om(page, suffix)
    page.locator(".st-key-nav_all_deals button").click()
    page.get_by_text("Needs your attention").wait_for()
    page.wait_for_timeout(1200)
    no_error_box(page, "on the dashboard")

    print("Top bar")
    bar = box(page, ".st-key-topbar")
    check("dark green background", css(page, ".st-key-topbar", "backgroundColor") == "rgb(19, 39, 30)",
          css(page, ".st-key-topbar", "backgroundColor"))
    check("spans the full width at the very top", bar["x"] == 0 and bar["y"] == 0 and abs(bar["width"] - width) < 2, bar)
    sign_out, badge, name = box(page, ".st-key-sign_out button"), box(page, ".role-badge"), box(page, ".st-key-nav_settings button")
    check("the role badge says ANALYST", page.locator(".role-badge").inner_text().strip() == "ANALYST"
          and page.locator(".st-key-nav_settings button").first.inner_text().strip().endswith("Riley Analyst (SAMPLE)"))
    page.screenshot(path=str(OUT / f"1b_top_bar{suffix}.png"), clip={"x": 0, "y": 0, "width": width, "height": 90})
    check("sign out is inside the bar", sign_out["y"] > 0 and sign_out["y"] + sign_out["height"] < bar["height"], sign_out)
    check("space between name and badge", badge["x"] - (name["x"] + name["width"]) >= 8)
    check("space between badge and sign out", sign_out["x"] - (badge["x"] + badge["width"]) >= 16)
    check("brand has a sparkle icon", "svg" in page.evaluate(
        "getComputedStyle(document.querySelector('.st-key-nav_home button'), '::before').backgroundImage"))
    check("brand font is Fraunces", "Fraunces" in css(page, ".st-key-nav_home button p", "fontFamily"))
    brand, all_deals = box(page, ".st-key-nav_home button"), box(page, ".st-key-nav_all_deals button")
    check("All deals link sits next to the brand, inside the bar", all_deals["x"] - (brand["x"] + brand["width"]) >= 16
          and all_deals["y"] > 0 and all_deals["y"] + all_deals["height"] < bar["height"], all_deals)
    title = page.get_by_role("heading", name="All deals").bounding_box()
    check("at least 32px between the top bar and the page title", title["y"] - bar["height"] >= 32, title["y"] - bar["height"])

    print("Floating AI button")
    fab = box(page, ".st-key-fab button")
    check("position is fixed", css(page, ".st-key-fab", "position") == "fixed")
    check("24px from the right and bottom", round(width - fab["x"] - fab["width"]) == 24
          and round(height - fab["y"] - fab["height"]) == 24, fab)
    check("round, 56px", fab["width"] == 56 and fab["height"] == 56 and css(page, ".st-key-fab button", "borderRadius") == "50%")
    page.mouse.wheel(0, 2000)
    page.wait_for_timeout(400)
    check("stays put when the page scrolls", box(page, ".st-key-fab button") == fab)
    page.mouse.wheel(0, -2000)
    page.locator(".st-key-fab button").hover()
    page.wait_for_timeout(400)
    label_opacity = page.evaluate("getComputedStyle(document.querySelector('.st-key-fab'), '::before').opacity")
    check("hover label appears", label_opacity == "1", label_opacity)
    shot("5_fab_hover")
    page.mouse.move(400, 400)

    print("Deal cards")
    for card in page.locator('[class*="st-key-deal_card_"]').all():
        card_box, pills = card.bounding_box(), card.locator(".pill").all()
        gap = min(card_box["y"] + card_box["height"] - (p.bounding_box()["y"] + p.bounding_box()["height"]) for p in pills)
        check("pills at least 16px above the card's bottom edge", gap >= 16, f"{gap:.0f}px")
    page.wait_for_timeout(300)
    shot("1_dashboard")

    print("Stat card filters")
    page.locator(".st-key-statcard_review").click(position={"x": 200, "y": 90})  # away from the label
    page.get_by_text("Showing: Needs Review (1)").wait_for()
    page.wait_for_timeout(400)  # let the colour transition finish before measuring it
    check("clicked card is marked selected", page.locator(".st-key-statcard_on_review").count() == 1)
    check("selected card has a green border", css(page, ".st-key-statcard_on_review", "borderLeftColor") == "rgb(29, 60, 47)")
    check("only matching deals are listed", page.locator('[class*="st-key-deal_card_"]').count() == 1)
    check("pointer cursor on cards", css(page, ".st-key-statcard_active", "cursor") == "pointer")
    page.mouse.move(400, 700)
    page.wait_for_timeout(400)
    shot("2_dashboard_filtered_needs_review")
    clear = page.get_by_role("button", name="Clear")
    check("small Clear button next to the Showing label", clear.count() == 1 and clear.bounding_box()["height"] <= 32
          and page.get_by_role("button", name="Show all deals").count() == 0)
    page.get_by_role("button", name="Active deals").click()
    page.get_by_text("Showing: Active deals (2)").wait_for()
    page.wait_for_timeout(700)  # let the list finish drawing before counting
    check("active deals filter lists 2", page.locator('[class*="st-key-deal_card_"]').count() == 2)
    page.get_by_role("button", name="Anomalies").click()
    page.get_by_text("Showing: Anomalies (1)").wait_for()
    page.get_by_role("button", name="Time saved").click()
    page.get_by_text("Time saved is not measured yet.").wait_for()
    page.wait_for_timeout(700)  # let the list finish drawing before counting
    check("time saved panel keeps every deal listed", page.locator('[class*="st-key-deal_card_"]').count() == 3)
    page.wait_for_timeout(400)
    shot("6_time_saved_panel")
    page.get_by_role("button", name="Review", exact=False).first.click()
    page.get_by_text("Showing: Needs Review (1)").wait_for()
    page.get_by_role("button", name="Clear").click()
    page.get_by_text("Needs your attention").wait_for()
    page.wait_for_timeout(700)  # let the list finish drawing before counting
    check("Clear resets the list", page.locator('[class*="st-key-deal_card_"]').count() == 3)
    page.get_by_role("button", name="Anomalies").click()
    page.get_by_text("Showing: Anomalies (1)").wait_for()
    page.locator(".st-key-nav_all_deals button").click()
    page.get_by_text("Needs your attention").wait_for()
    page.wait_for_timeout(700)  # let the list finish drawing before counting
    check("All deals in the top bar clears the filter", page.locator('[class*="st-key-deal_card_"]').count() == 3)
    no_error_box(page, "after using the filters")

    print("New deal")
    new_button = box(page, ".st-key-new_deal button")
    title = page.get_by_role("heading", name="All deals").bounding_box()
    check("+ New deal is dark green with white text", css(page, ".st-key-new_deal button", "backgroundColor") == "rgb(29, 60, 47)"
          and css(page, ".st-key-new_deal button p", "color") == "rgb(255, 255, 255)", css(page, ".st-key-new_deal button", "backgroundColor"))
    check("+ New deal is at the top right, level with the title", new_button["x"] > width * 0.75
          and abs((new_button["y"] + new_button["height"] / 2) - (title["y"] + title["height"] / 2)) < 12, new_button)
    check("+ New deal has a plus icon", "add" in page.locator(".st-key-new_deal button").inner_text())
    page.locator(".st-key-new_deal button").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_text("How do you want to start?").wait_for()
    page.wait_for_timeout(800)
    no_error_box(page, "with the New deal dialog open")
    check("upload form has name, type, location and a file box", dialog.get_by_label("Deal name").count() == 1
          and dialog.get_by_text("Property type").count() == 1 and dialog.get_by_label("Location").count() == 1
          and dialog.locator('[data-testid="stFileUploader"]').count() == 1)
    shot("7_new_deal_upload")
    dialog.get_by_text("Describe it to the AI", exact=True).click()
    dialog.get_by_text("What do you know about the deal?").wait_for()
    page.wait_for_timeout(800)
    no_error_box(page, "on the describe tab of New deal")
    check("describe form has a text box and a Draft with AI button", dialog.locator("textarea").count() >= 1
          and dialog.get_by_role("button", name="Draft with AI").count() == 1)
    dialog.locator("textarea").first.fill("Oakmere Depot is a 40,000 sf warehouse in Fort Worth with three tenants.")
    page.wait_for_timeout(300)
    check("describe box has the record control", dialog.get_by_text("Record or upload audio").count() == 1)
    shot("8_new_deal_describe")
    dialog.get_by_text("Record or upload audio").click()
    dialog.get_by_text("Audio is sent to Gemini for transcription and is not saved.").wait_for()
    page.wait_for_timeout(600)
    shot("8b_new_deal_describe_recorder_open")
    # A real upload through the browser, using only a T-12 so that nothing is sent to Gemini.
    dialog.get_by_text("Upload files", exact=True).click()
    dialog.get_by_label("Deal name").wait_for()
    dialog.get_by_label("Deal name").fill("Screenshot Test Depot (made up)")
    dialog.get_by_label("Location").fill("Testville")
    dialog.locator('input[type="file"]').set_input_files(str(ROOT / "sample_data" / "t12.xlsx"))
    dialog.get_by_text("t12.xlsx").first.wait_for()
    dialog.get_by_role("button", name="Create deal and read files").click()
    page.get_by_text("Created 'Screenshot Test Depot (made up)'.").wait_for()
    page.wait_for_timeout(1000)
    no_error_box(page, "after creating a deal from an upload")
    check("dialog closes after creating", page.get_by_role("dialog").count() == 0)
    check("the new deal is on the dashboard straight away",
          page.get_by_role("button", name="Screenshot Test Depot (made up)").count() == 1)
    check("result message says the T-12 was saved but not read", page.get_by_text("t12.xlsx: Saved, not read").count() == 1)
    shot("9_dashboard_after_new_deal")
    page.locator(".st-key-nav_all_deals button").click()
    page.wait_for_timeout(800)

    print("AI dialog")
    page.locator(".st-key-fab button").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_text("Ask about", exact=True).wait_for()
    page.wait_for_timeout(1000)
    no_error_box(page, "with the AI dialog open on All deals")
    check("assistant chat has the record control", dialog.get_by_text("Record or upload audio").count() == 1)
    picker = dialog.locator('[data-testid="stSelectbox"]')
    check("dialog has the deal picker on All deals", "All deals" in picker.inner_text() or picker.locator("input").input_value() == "All deals",
          picker.inner_text())
    check("dialog has a chat box", dialog.locator("textarea").count() == 1)
    check("web search switch is disabled", dialog.locator("input[type=checkbox]").first.is_disabled())
    shot("3_ai_dialog")
    picker.locator("input").click()
    page.get_by_role("option").nth(4).wait_for()  # the list fills in a moment after it opens
    shot("3a_ai_dialog_picker_open")
    options = page.get_by_role("option").all_inner_texts()
    check("picker lists All deals plus each deal", len(options) == 5 and options[0] == "All deals", options)
    page.get_by_role("option", name="Fallowmere", exact=False).click()
    dialog.get_by_text("this deal's saved data", exact=False).first.wait_for()
    page.wait_for_timeout(800)
    no_error_box(page, "with the AI dialog on a single deal")
    shot("3b_ai_dialog_one_deal")
    page.keyboard.press("Escape")
    page.wait_for_timeout(1200)
    check("dialog closes", page.get_by_role("dialog").count() == 0)

    print("Deal page and tabs")
    card = page.locator('[class*="st-key-deal_card_"]').first
    card_box = card.bounding_box()
    card.click(position={"x": card_box["width"] - 30, "y": card_box["height"] - 14})  # far corner, not the name
    page.get_by_text("Extracted fields").wait_for()
    page.wait_for_timeout(1000)
    no_error_box(page, "on the deal page")
    tabs = page.get_by_role("tab")
    heights = [round(tab.bounding_box()["height"]) for tab in tabs.all()]
    check("six tabs, each at least 44px tall", len(heights) == 6 and min(heights) >= 44, heights)
    check("tab text is 16px", css(page, '.stTabs [role="tab"] p', "fontSize") == "16px")
    ai = '.stTabs [role="tab"]:last-of-type'
    check("Ask AI is gold", css(page, ai, "backgroundColor") == "rgb(201, 162, 39)", css(page, ai, "backgroundColor"))
    check("Ask AI is an oval pill", float(css(page, ai, "borderTopLeftRadius").replace("px", "")) >= 22, css(page, ai, "borderTopLeftRadius"))
    check("Ask AI text is dark green", css(page, ai, "color") == "rgb(19, 39, 30)", css(page, ai, "color"))
    check("Ask AI has a shadow", css(page, ai, "boxShadow") != "none")
    check("Ask AI has a sparkle icon", "auto_awesome" in tabs.last.inner_text(), tabs.last.inner_text())
    check("active tab has a green underline", "inset" in css(page, '.stTabs [role="tab"][aria-selected="true"]', "boxShadow"))
    check("top bar and AI button are on the deal page too",
          css(page, ".st-key-topbar", "position") == "fixed" and css(page, ".st-key-fab", "position") == "fixed")
    crumb = box(page, ".st-key-breadcrumb")
    check("breadcrumb reads All deals > deal name", "Fallowmere" in page.locator(".crumb .here").inner_text()
          and page.locator(".st-key-back_to_deals button").inner_text().strip() == "All deals")
    check("at least 32px between the top bar and the breadcrumb", crumb["y"] - 67 >= 32, crumb["y"] - 67)
    shot("4_deal_tabs")

    print("Review tab")
    header = box(page, ".st-key-deal_header")
    check("header card has the name, source chip, facts line and status", page.locator(".deal-title").count() == 1
          and "from rent_roll.xlsx" in page.locator(".chip").first.inner_text()
          and "12 units · 154,600 SF · Extracted" in page.locator(".st-key-deal_header .deal-meta").inner_text()
          and page.locator(".st-key-deal_header .deal-pills .pill").count() == 1)
    check("Documents tab shows a count", "2" in tabs.nth(1).inner_text(), tabs.nth(1).inner_text())
    fields, snapshot = box(page, ".st-key-card_fields"), box(page, ".st-key-card_snapshot")
    check("two columns: wide left, narrow right", snapshot["x"] > fields["x"] + fields["width"]
          and fields["width"] > snapshot["width"] * 1.6, (fields["width"], snapshot["width"]))
    for key in ("fields", "narrative", "research", "snapshot", "takeaways", "sources"):
        check(f"card present: {key}", page.locator(f".st-key-card_{key}").count() == 1)
    check("12 of 12 units read", "12 of 12 units read" in page.locator(".st-key-card_fields").inner_text())
    snapshot_text = page.locator(".st-key-card_snapshot").inner_text()
    check("snapshot has no occupancy or cap rate row", "Occupancy\n" not in snapshot_text and "Cap rate\n" not in snapshot_text)
    check("no Deploy button", page.get_by_role("button", name="Deploy").count() == 0)
    tall_shot(page, f"12_review{suffix}")

    print("Resolve flags")
    card = page.locator('[class*="st-key-flagcard_open_"]').first
    check("a decision card for the open flag, with the rule and the exact numbers",
          "Unit 110" in card.inner_text() and "20.33" in card.inner_text() and "17.19" in card.inner_text()
          and card.get_by_role("button", name="This is wrong - fix it").count() == 1
          and card.get_by_role("button", name="This is correct - confirm it").count() == 1)
    card.scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    shot("17_flag_card")
    card.get_by_role("button", name="This is correct - confirm it").click()
    card.get_by_text("Why is it correct?").wait_for()
    card.get_by_text("Confirmed with property manager", exact=True).click()
    card.locator("textarea").fill("Called the property manager; the lab space carries a fit-out premium.")
    card.locator("textarea").press("Tab")
    page.wait_for_timeout(1000)
    confirm_button = card.locator('[class*="st-key-confirm_"][class*="_go"] button')
    check("the confirm panel has reason chips, a note and a Confirm button that unlocks", confirm_button.is_enabled())
    card.scroll_into_view_if_needed()
    shot("18_confirm_panel")
    card.get_by_role("button", name="Cancel").click()
    page.wait_for_timeout(800)
    card = page.locator('[class*="st-key-flagcard_open_"]').first
    card.get_by_role("button", name="This is wrong - fix it").click()
    card.get_by_label("Monthly rent").wait_for()
    card.get_by_label("Monthly rent").fill("2400")
    card.get_by_label("Monthly rent").press("Tab")
    card.get_by_text("Before and after").wait_for()
    page.wait_for_timeout(600)
    preview = card.locator("table.preview").inner_text()
    check("the fix preview lists the change and every recomputed field", "Recomputed: annual rent = monthly rent x 12" in preview
          and "Recomputed: rent/SF = annual rent / SF" in preview)
    card.scroll_into_view_if_needed()
    tall_shot(page, f"19_fix_panel_preview{suffix}", height=2000)
    card.get_by_role("button", name="Cancel").click()
    page.wait_for_timeout(800)
    card = page.locator('[class*="st-key-flagcard_open_"]').first
    card.get_by_role("button", name="This is wrong - fix it").click()
    card.get_by_text("Tell me what is wrong").first.wait_for()
    page.wait_for_timeout(500)

    print("Tell the AI what is wrong (simulated AI reply)")
    check("the top bar says the AI is simulated", page.get_by_text("SIMULATED AI").count() == 1)
    card.locator("textarea").first.fill("Unit 110's monthly rent should be $2,400. The rest was a one-off fit-out charge.")
    card.locator("textarea").first.press("Tab")
    page.wait_for_timeout(600)
    card.locator('[class*="st-key-understand_"] button').first.click()
    card.get_by_text("Here is what I understood").wait_for()
    page.wait_for_timeout(800)
    proposal = card.locator('[class*="st-key-proposal_"]').first
    check("the AI's understanding, a dropped suggestion and a before/after proposal are shown",
          "1 suggestion could not be applied: unit 999 is not in this deal" in card.inner_text()
          and "Proposed change to unit 110" in proposal.inner_text()
          and all(proposal.get_by_role("button", name=n).count() == 1 for n in ("Apply", "Edit", "Cancel")))
    card.get_by_text("Here is what I understood").scroll_into_view_if_needed()
    page.mouse.move(1300, 850)
    page.keyboard.press("Escape")  # close the hover tooltip left by the automated click
    page.wait_for_timeout(600)
    tall_shot(page, f"21_fix_panel_ai_proposal{suffix}", height=2300)
    proposal.locator('[class*="st-key-ai_apply_"] button').click()
    page.get_by_text("Applied (AI-assisted).").wait_for()
    page.wait_for_timeout(800)
    check("Apply saves it marked AI-assisted and the flag is corrected",
          "AI-assisted" in page.locator(".st-key-card_timeline").inner_text()
          and page.locator('[class*="st-key-flagcard_corrected_"]').count() == 1)
    no_error_box(page, "after applying an AI-assisted change")
    # Put the sample data back for the steps below, which also shows Undo working.
    page.locator('.st-key-card_timeline [class*="st-key-undo_"] button').first.click()
    page.get_by_text("Undone. The old value is back").wait_for()
    page.wait_for_timeout(800)
    check("Undo restores the value and the flag is open again", page.locator('[class*="st-key-flagcard_open_"]').count() == 1
          and "Undone" in page.locator(".st-key-card_timeline").inner_text())

    print("Edit a cell")
    table = page.locator(".st-key-card_fields [data-testid='stDataFrame']")
    table.scroll_into_view_if_needed()
    page.wait_for_timeout(500)
    tbox = table.bounding_box()
    # Click the Tenant cell of the first row (columns: Unit, Flag, Tenant ...); the grid is a canvas.
    page.mouse.wheel(0, -250)  # keep the first row clear of the fixed top bar
    page.wait_for_timeout(500)
    tbox = table.bounding_box()  # measured again after scrolling
    page.mouse.move(tbox["x"] + 230, tbox["y"] + 54)
    page.wait_for_timeout(300)
    page.mouse.down()
    page.wait_for_timeout(120)
    page.mouse.up()
    page.wait_for_timeout(2500)
    page.get_by_text("Unit 101 · Tenant").wait_for()
    field = page.locator(".st-key-card_fields").get_by_label("Tenant")
    field.fill("Northfield Pallet Company")
    page.locator(".st-key-card_fields").get_by_label("Why are you changing it? (required)").fill("Tenant name per the signed lease.")
    page.locator(".st-key-card_fields").get_by_label("Why are you changing it? (required)").press("Tab")
    page.wait_for_timeout(600)
    page.locator(".st-key-card_fields").get_by_role("button", name="Save changes").click()
    page.get_by_text("Saved.").first.wait_for()
    page.wait_for_timeout(1000)
    check("a saved cell edit shows in the timeline with who, why and Manual", "Tenant name per the signed lease." in
          page.locator(".st-key-card_timeline").inner_text() and "Manual" in page.locator(".st-key-card_timeline").inner_text())
    check("the edited cell is counted under the table", "1 value changed by a person" in page.locator(".st-key-card_fields").inner_text())
    no_error_box(page, "after editing a cell")
    page.locator(".st-key-card_timeline").scroll_into_view_if_needed()
    page.wait_for_timeout(400)
    shot("20_timeline")

    print("Approval")
    approve_button = page.locator(".st-key-approve_start button").last
    panel_text = page.locator(".st-key-card_approval").inner_text()
    check("Review and approve is locked while a flag is open", approve_button.is_disabled()
          and re.search(r"Flags resolved: (\d+) of (\d+)", panel_text).group(1) != re.search(r"Flags resolved: (\d+) of (\d+)", panel_text).group(2),
          panel_text.split("\n")[1:2])
    card = page.locator('[class*="st-key-flagcard_open_"]').first
    card.get_by_role("button", name="This is correct - confirm it").click()
    card.get_by_text("Why is it correct?").wait_for()
    card.get_by_text("Special lease - verified", exact=True).click()
    card.locator("textarea").fill("Signed lease includes a lab fit-out premium.")
    card.locator("textarea").press("Tab")
    page.wait_for_timeout(800)
    card.locator('[class*="st-key-confirm_"][class*="_go"] button').click()
    page.locator('[class*="st-key-flagcard_confirmed_"]').wait_for()
    page.wait_for_timeout(800)
    check("a confirmed flag stays visible, marked reviewed in green", "Reviewed: confirmed by Riley Analyst (SAMPLE)" in
          page.locator('[class*="st-key-flagcard_confirmed_"]').inner_text())
    approve_button = page.locator(".st-key-approve_start button").last
    counts = re.search(r"Flags resolved: (\d+) of (\d+)", page.locator(".st-key-card_approval").inner_text()).groups()
    check("Review and approve unlocks once every flag is resolved", approve_button.is_enabled() and counts[0] == counts[1], counts)
    page.locator(".st-key-card_approval").scroll_into_view_if_needed()
    shot("22_approval_panel_ready")
    approve_button.click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_text("Every change made").wait_for()
    page.wait_for_timeout(800)
    check("the approve dialog lists confirmed flags and every change", "1 flag(s) confirmed" in dialog.inner_text()
          and "Northfield Pallet Co." in dialog.inner_text() and "Northfield Pallet Company" in dialog.inner_text())
    shot("23_approval_dialog")
    dialog.get_by_role("button", name=re.compile("Approve deal")).click()
    page.get_by_text("Deal approved. Values and flags are now locked.").wait_for()
    page.wait_for_timeout(1000)
    no_error_box(page, "after approving")
    check("approved banner, locked edits and Reopen are shown", page.get_by_text("Approved by Riley Analyst (SAMPLE) on").count() >= 1
          and page.locator('.st-key-card_timeline [class*="st-key-undo_"] button').first.is_disabled()
          and page.locator(".st-key-reopen_start button").count() == 1)
    check("the Download button stays available", page.locator(".st-key-review_download button").last.is_enabled())
    page.mouse.wheel(0, -4000)
    page.wait_for_timeout(400)
    shot("24_approved_state")
    page.locator(".st-key-reopen_start button").last.click()
    page.locator(".st-key-card_approval textarea").fill("Re-opening to finish the screenshot walk-through.")
    page.locator(".st-key-card_approval textarea").press("Tab")
    page.wait_for_timeout(600)
    page.locator(".st-key-reopen_confirm button").last.click()
    page.get_by_text("Reopened for changes. The reason is in the Activity timeline.").wait_for()
    check("reopening needs a reason and is logged", "Reopened for changes" in page.locator(".st-key-card_timeline").inner_text())
    check("Generate draft button is offered and nothing has been drafted", page.get_by_role("button", name="Generate draft").count() == 1
          and page.get_by_role("tabpanel").first.locator(".ai-label").count() == 0)
    # Show what a draft looks like without calling Gemini: put two made-up drafts straight into the
    # throwaway database, exactly as the drafting service would save them.
    add_sample_drafts()
    page.reload()
    sign_in_again(page)
    page.locator('[class*="st-key-deal_card_"]').first.click()
    page.locator(".ai-label").wait_for()
    page.wait_for_timeout(1000)
    narrative = page.locator(".st-key-card_narrative")
    check("draft is labelled as AI-drafted and not sent", "AI-drafted - edit anything before it goes out" in narrative.inner_text()
          and "Generated, not sent" in narrative.inner_text())
    check("a draft with a figure that is not in the data shows a warning and locks Approve",
          "figures that are not in the deal data: 6.5, 19,000,000" in narrative.inner_text()
          and narrative.get_by_role("button", name="Approve").is_disabled())
    narrative.scroll_into_view_if_needed()
    tall_shot(page, f"13_review_draft_warning{suffix}")
    narrative.get_by_role("button", name="Edit").click()
    narrative.get_by_role("button", name="Save edits").wait_for()
    narrative.locator("textarea").fill("The rent roll shows 12 units totalling 154,600 SF, with average rent of $8.84 per SF. "
                                       "Unit 110 is flagged and needs confirmation before these figures are used.")
    narrative.get_by_role("button", name="Save edits").click()
    narrative.get_by_text("Checked: every number in this draft").wait_for()
    check("after a person edits it, the check passes and Approve unlocks",
          narrative.get_by_role("button", name="Approve").is_enabled() and "then edited by a person" in narrative.inner_text())
    tall_shot(page, f"13b_review_draft_edited{suffix}")
    narrative.get_by_role("button", name="Approve").click()
    narrative.get_by_text("Approved", exact=True).first.wait_for()
    check("a person can approve it", narrative.get_by_role("button", name="Approve").is_disabled())
    no_error_box(page, "after editing and approving a draft")

    print("Market research")
    research_card = page.locator(".st-key-card_research")
    check("research has not run and says what it is about", "Not run yet" in research_card.inner_text()
          and "not about this property" in research_card.inner_text()
          and research_card.get_by_role("button", name="Run research").count() == 1)
    # Findings are produced by the real research service, but fed simulated search results and a
    # simulated Gemini reply (tests/research_fakes.py). No search and no AI request is made.
    add_simulated_research()
    page.reload()
    sign_in_again(page)
    page.locator('[class*="st-key-deal_card_"]').first.click()
    page.locator(".finding-topic").first.wait_for()
    page.wait_for_timeout(1000)
    research_card = page.locator(".st-key-card_research")
    text = research_card.inner_text()
    check("five topics", research_card.locator(".finding-topic").count() == 5)
    check("tier labels, source names, dates and figures are shown", all(part in text for part in
          ("Tier 1", "Tier 2", "Tier 3", "bls.gov", "cbre.com", "2026-09-20", "4.1%", "no figure stated", "FRED, St. Louis Fed")))
    check("sources that disagree are tagged red and every figure is shown", "Sources disagree" in text
          and "6.2%" in text and "7.5%" in text and "7.0%" in text
          and css(page, ".finding-topic .pill.flag", "backgroundColor") == "rgb(251, 225, 223)")
    check("simulated findings carry a SIMULATED chip and cannot be accepted",
          research_card.locator(".chip.simulated").count() == 2
          and all(card.get_by_role("button", name="Accept").is_disabled()
                  for card in research_card.locator('[class*="st-key-finding_simulated_"]').all()))
    check("skipped sources are counted", "1 source skipped" in text)
    page.locator(".finding-topic").first.scroll_into_view_if_needed()
    page.wait_for_timeout(400)
    shot("14b_research_sources_disagree")
    research_card.get_by_role("button", name="Accept").last.click()
    research_card.locator('[class*="st-key-finding_accepted_"]').wait_for()
    # Dismiss a finding the recommendations below do not rely on (the last one, a Census figure).
    research_card.locator('[class*="st-key-finding_new_"]').last.get_by_role("button", name="Dismiss").click()
    research_card.locator('[class*="st-key-finding_dismissed_"]').wait_for()
    page.wait_for_timeout(600)
    check("a person can accept one and dismiss another", "Accepted" in research_card.inner_text()
          and "Dismissed" in research_card.inner_text())
    no_error_box(page, "with research findings showing")
    tall_shot(page, f"14_review_research{suffix}", height=4200)
    print("Recommendations tab")
    add_simulated_recommendations()
    page.reload()
    sign_in_again(page)
    page.locator('[class*="st-key-deal_card_"]').first.click()
    page.get_by_role("tab").nth(3).wait_for()
    page.get_by_role("tab").nth(3).click()
    page.get_by_text("AI suggestions. A person decides.").wait_for()
    page.wait_for_timeout(1200)
    no_error_box(page, "on the Recommendations tab")
    tabs = page.get_by_role("tab")
    labels = [t.inner_text() for t in tabs.all()]
    check("tabs are Review, Documents, Data, Recommendations, OM, Ask AI",
          len(labels) == 6 and all(word in label for word, label in zip(("Review", "Documents", "Data", "Recommendations", "OM", "Ask AI"), labels))
          and css(page, '.stTabs [role="tab"]:last-of-type', "backgroundColor") == "rgb(201, 162, 39)")
    panel = page.get_by_role("tabpanel")
    rule_cards, ai_cards = panel.locator('[class*="st-key-rec_rule_"]'), panel.locator('[class*="st-key-rec_ai_"]')
    # Unit 110's flag was confirmed earlier in this walk-through, so its "confirm unit 110" card no longer shows.
    check("both kinds of card are shown and labelled", rule_cards.count() >= 2 and ai_cards.count() == 2
          and "from the deal's data" in rule_cards.first.inner_text().lower()
          and "from market research" in ai_cards.first.inner_text().lower())
    check("rule cards show the rule and exact numbers", "Rule: Leases ending in the next 12 months" in panel.inner_text()
          and "44,700 SF, 28.9% of total SF" in panel.inner_text()
          and "Confirm unit 110" not in panel.inner_text())
    check("evidence chips show source, tier, date and connection",
          "FRED, St. Louis Fed · Tier 1 · 2026-08-01 · FRED (St. Louis Fed)" in panel.inner_text())
    check("a Sources disagree tag on the evidence", ai_cards.locator(".pill.flag", has_text="Sources disagree").count() == 1)
    # "N suggestions removed" appears right after a click on Generate; that path is covered by tests/test_app.py,
    # because clicking it here would call the real Gemini.
    check("the unverifiable suggestion was not saved", "Rents will rise 9%" not in panel.inner_text())
    check("SIMULATED chips mark the findings that were not used", panel.locator(".chip.simulated").count() == 2
          and "Not used: simulated findings" in panel.inner_text())
    check("each card has Accept, Dismiss and Add to deal notes", all(
          card.get_by_role("button", name=name).count() == 1 for card in rule_cards.all() + ai_cards.all()
          for name in ("Accept", "Dismiss", "Add to deal notes")))
    shot("16_recommendations_top")
    tall_shot(page, f"16_recommendations{suffix}", height=3300)
    rule_cards.first.get_by_role("button", name="Accept").click()
    panel.locator('[class*="st-key-rec_rule_accepted_"]').wait_for()
    tabs.first.click()
    page.get_by_text("Accepted recommendations").wait_for()
    check("an accepted recommendation shows on the Review tab", page.locator(".st-key-card_accepted_recs").count() == 1)
    add_simulated_research(nothing_found=True)
    page.reload()
    sign_in_again(page)
    page.locator('[class*="st-key-deal_card_"]').first.click()
    page.locator(".finding-topic").first.wait_for()
    research_card = page.locator(".st-key-card_research")
    check("when nothing is found it says so and offers nothing to accept",
          research_card.inner_text().count("No reliable public sources found.") == 4
          and research_card.get_by_role("button", name="Accept").count() == 0)
    research_card.scroll_into_view_if_needed()
    page.wait_for_timeout(400)
    shot("14c_research_nothing_found")
    page.mouse.wheel(0, -6000)
    page.wait_for_timeout(300)
    tabs = page.get_by_role("tab")
    page.locator(".st-key-go_documents button").click()
    page.locator(".docs-summary").first.wait_for()
    page.wait_for_timeout(800)
    check("link jumps to the Documents tab", tabs.nth(1).get_attribute("aria-selected") == "true")
    tabs.first.click()
    page.get_by_text("Deal snapshot").wait_for()
    page.mouse.wheel(0, -8000)  # the fixed top bar must not cover the tabs
    page.wait_for_timeout(300)
    tabs.last.click()
    page.get_by_text("Web search: coming in a later step.").first.wait_for()
    page.mouse.move(400, 800)
    page.wait_for_timeout(600)
    no_error_box(page, "on the Ask AI tab")
    shot("4b_deal_tabs_ask_ai_active")

    print("Record button in the deal chat")
    panel = page.get_by_role("tabpanel")
    recorder = panel.locator(".st-key-chat_1_voice")
    check("record control with a microphone icon is under the chat box",
          recorder.count() == 1 and "mic" in recorder.inner_text() and "Record or upload audio" in recorder.inner_text())
    recorder.locator("summary").click()
    panel.get_by_text("Audio is sent to Gemini for transcription and is not saved.").wait_for()
    page.wait_for_timeout(800)
    check("privacy notice is shown next to it", True)
    check("has a microphone recorder and an audio upload box", panel.locator('[data-testid="stAudioInput"]').count() == 1
          and panel.locator('[data-testid="stFileUploader"]').count() == 1)
    transcribe_button = panel.get_by_role("button", name="Transcribe")
    check("Transcribe is disabled until there is audio", transcribe_button.is_disabled())
    no_error_box(page, "with the recorder open")
    shot("10_chat_record_button")
    if FAKE_MICROPHONE:
        # Chrome's built-in fake microphone (a test tone). This shows the recorder works in Chrome.
        # It is not your real microphone and not Safari. Transcribe is never pressed, so nothing is sent.
        try:
            audio_box = panel.locator('[data-testid="stAudioInput"]')
            print("  info recorder buttons:", [b.get_attribute("aria-label") or b.inner_text() for b in audio_box.locator("button").all()])
            audio_box.get_by_role("button", name="Record").click()
            page.wait_for_timeout(3000)
            print("  info while recording:", [b.get_attribute("aria-label") or b.inner_text() for b in audio_box.locator("button").all()],
                  audio_box.inner_text().replace("\n", " ")[-20:])
            audio_box.get_by_role("button", name="Stop recording").click()
            page.wait_for_timeout(3000)
            check("fake microphone: a recording unlocks Transcribe", transcribe_button.is_enabled())
            shot("10b_chat_after_fake_recording")
        except Exception as exc:
            check("fake microphone: a recording unlocks Transcribe", False, str(exc)[:120])
    else:
        print("  skip microphone recording is not tried in this browser engine")

    print("Notes on the Review tab")
    tabs.first.click()
    panel = page.get_by_role("tabpanel")
    panel.get_by_role("heading", name="Notes").scroll_into_view_if_needed()
    panel.get_by_label("Add a note").fill("Seller prefers a quick close.\nCall back Friday.")
    panel.get_by_role("button", name="Save note").click()
    page.locator(".note-text").first.wait_for()
    page.wait_for_timeout(600)
    check("a typed note is shown as written, with its source", "Seller prefers a quick close." in page.locator(".note-text").first.inner_text()
          and "Typed" in page.locator(".note-meta").first.inner_text())
    no_error_box(page, "after saving a note")
    page.locator(".note-text").first.scroll_into_view_if_needed()
    shot("11_deal_notes")
    page.mouse.wheel(0, -5000)

    print("Connections page")
    page.locator(".st-key-nav_connections button").click()
    page.get_by_role("heading", name="Connections").wait_for()
    page.wait_for_timeout(1200)
    no_error_box(page, "on the Connections page")
    cards = page.locator('[class*="st-key-conn_card_"]:not([class*="st-key-conn_card_inbox_"])')
    check("a card for each of the 11 sources", cards.count() == 11)
    inbox = page.locator('[class*="st-key-conn_card_inbox_"]')
    check("calendar and email cards say Not connected", inbox.count() == 4
          and all("Not connected" in text for text in inbox.all_inner_texts()))
    check("the How sources are used note is there", "No website is ever scraped" in page.locator(".st-key-card_how_sources").inner_text())
    check("the Broker can use every switch",
          not any(t.is_disabled() for t in page.locator('[class*="st-key-switch_"] input').all()))
    texts = page.locator('[class*="st-key-conn_card_"]').all_inner_texts()
    check("no key appears anywhere on the page", not any("AIza" in t or "tvly-" in t for t in texts))
    page.locator(".st-key-connect_demo_zillow button").click()
    page.get_by_text("Zillow cannot be connected").wait_for()
    tall_shot(page, f"15_connections{suffix}", height=2600)

    print("Going home")
    page.locator(".st-key-nav_home button").click()
    page.get_by_text("Your projects").wait_for()
    check("the logo goes to Home", page.locator(".home-greeting").count() == 1)
    page.locator(".st-key-nav_all_deals button").click()
    page.get_by_text("Needs your attention").wait_for()
    page.locator('[class*="st-key-deal_card_"]').first.click()
    page.get_by_role("tab", name="Review").click()  # a deal opens on the tab used last
    page.get_by_text("Extracted fields").wait_for()
    page.locator(".st-key-back_to_deals button").click()
    page.get_by_text("Needs your attention").wait_for()
    check("the breadcrumb link goes to the dashboard", page.get_by_role("heading", name="All deals").count() == 1)
    check_documents(page, "", "desktop")
    check_new_property_and_slides(page, "", "desktop")
    check_chat(page, "", "desktop")
    check_home_scrolling(page, suffix)
    check_empty_feed(page, suffix)


def overflow(page):
    """How many pixels the page is wider than the screen (0 means no sideways scrolling)."""
    return page.evaluate("Math.max(document.documentElement.scrollWidth, document.body.scrollWidth) - window.innerWidth")


def small_targets(page, limit=44):
    """Visible things to tap (buttons, links, tabs, chips) shorter than `limit` px, by label."""
    return page.evaluate("""(limit) => [...document.querySelectorAll('button, a[href], [role="tab"], summary')].filter(b => {
        const r = b.getBoundingClientRect(); const style = getComputedStyle(b);
        return r.width > 2 && r.height > 2 && r.height < limit && style.visibility !== 'hidden' && style.display !== 'none'
          && r.bottom > 0 && !b.closest('[data-testid="stDataFrame"]') && !b.closest('[data-testid="stTooltipIcon"]')
          && !b.closest('[data-testid="stTooltipHoverTarget"]') && b.getAttribute('tabindex') !== '-1';
      }).map(b => (b.innerText || b.getAttribute('aria-label') || b.tagName).trim().replace(/\\s+/g, ' ').slice(0, 30))""", limit)


def small_text(page, limit=16):
    """Visible body-text paragraphs smaller than `limit` px (captions, labels and pills are left out)."""
    return page.evaluate("""(limit) => [...document.querySelectorAll(
        '.stMarkdown p, .stMarkdown li, .om-item-why, .feed-message, .rec-why, .finding-summary, .om-value, .om-q-text')]
      .filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0
          && !e.closest('[data-testid="stCaptionContainer"]') && !e.closest('.st-key-bottom_nav') && !e.closest('.st-key-topbar')
          && !e.closest('[data-testid="stWidgetLabel"]') && !e.closest('button')
          && parseFloat(getComputedStyle(e).fontSize) < limit; })
      .map(e => e.innerText.trim().slice(0, 30))""", limit)


def add_sample_documents():
    """In the script's own database only: made-up files in every document status for Fallowmere."""
    import io
    import sqlite3
    from PIL import Image
    from pypdf import PdfWriter
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from services import documents
    db_path, uploads = OUT / "tmp" / "screenshots.db", OUT / "tmp" / "uploads"
    conn = sqlite3.connect(db_path)
    fallowmere = conn.execute("SELECT id FROM deals WHERE name LIKE 'Fallowmere%'").fetchone()[0]
    conn.close()

    def pdf(password=None):
        writer = PdfWriter()
        writer.add_blank_page(width=300, height=300)
        if password:
            writer.encrypt(password)
        out = io.BytesIO()
        writer.write(out)
        return out.getvalue()
    photo = io.BytesIO()
    Image.new("RGB", (800, 500), (120, 150, 170)).save(photo, "PNG")
    rent_roll = (ROOT / "sample_data" / "rent_roll.xlsx").read_bytes()
    documents.add_documents(fallowmere, [("Fallowmere BOV (sample).pdf", pdf()),
                                         ("Fallowmere appraisal - locked (sample).pdf", pdf("made-up-password")),
                                         ("Front of building (sample).png", photo.getvalue()),
                                         ("fallowmere_rent_roll_v2 (sample).xlsx", rent_roll)],
                            db_path=db_path, upload_dir=uploads)
    return fallowmere


def add_empty_deal():
    import sqlite3
    conn = sqlite3.connect(OUT / "tmp" / "screenshots.db")
    with conn:
        conn.execute("INSERT INTO deals (owner_id, name, property_type, submarket, status) VALUES "
                     "(1, 'Larkspur Yard (SAMPLE - fictional)', 'Industrial', 'Nowhere Flats (fictional)', 'New')")
    conn.close()


def open_documents_tab(page, deal_name, deals_button):
    page.locator(deals_button).click()
    page.get_by_text("Needs your attention").wait_for()
    page.locator('[class*="st-key-deal_card_"]', has_text=deal_name).locator("button").first.click()
    page.locator(".deal-title").wait_for()
    tab = page.get_by_role("tab", name="Documents")
    tab.scroll_into_view_if_needed()
    tab.click()
    page.locator(".st-key-docs_upload").first.wait_for()
    page.wait_for_timeout(1500)


def check_documents(page, prefix, size="desktop"):
    """The Documents tab: every status chip, the locked-file box, the upload area, the empty state, and a
    Home feed card that opens one document."""
    print(f"Documents tab ({size})")
    phone = size == "phone"
    width = page.viewport_size["width"]
    add_sample_documents()
    home = ".st-key-bnav_home button" if phone else ".st-key-nav_home_link button"
    deals_button = ".st-key-bnav_deals button" if phone else ".st-key-nav_all_deals button"
    page.locator(home).click()
    page.get_by_text("Your projects").wait_for()
    page.wait_for_timeout(1500)
    card = page.locator('[class*="st-key-feeditem_"]', has_text="needs a password before it can be read").first
    card.scroll_into_view_if_needed()
    page.screenshot(path=str(OUT / f"{prefix}d0_feed_document_item.png"))
    card.get_by_role("button", name="Open document").click()
    page.locator(".docs-summary").first.wait_for()
    page.wait_for_timeout(2500)
    check("a feed card opens the deal's Documents tab", page.get_by_role("tab", name="Documents").get_attribute("aria-selected") == "true")
    locked = page.locator('[class*="st-key-doc_card_"]', has_text="appraisal - locked")
    check("the feed card's document is brought into view", locked.is_visible() and locked.bounding_box()["y"] < page.viewport_size["height"],
          locked.bounding_box())
    no_error_box(page, "on the Documents tab")
    check(f"no sideways scrolling on the Documents tab ({size})", overflow(page) <= 1, f"{overflow(page)}px")
    summary = page.locator(".docs-summary").first.inner_text()
    check("the summary counts every status", summary.startswith("6 documents:") and "needs a password" in summary
          and "reference only" in summary and "not read yet" in summary and "2 read" in summary, summary)
    chips = set(page.locator('[class*="st-key-doc_card_"] .pill').all_inner_texts())
    check("every status chip is shown", chips >= {"Read", "Received", "Reference only", "Needs password"}, chips)
    check("the locked file has a password box and Unlock", page.locator('[class*="st-key-doc_lock_"] input[type="password"]').count() == 1
          and page.locator('[class*="st-key-doc_unlock_"] button').count() == 1)
    check("Read it now is offered for the unread rent roll", page.get_by_role("button", name="Read it now").count() == 1)
    if phone:
        small = small_targets(page)
        check("every tap target is at least 44px tall on the Documents tab", not small, small[:8])
        cards = page.locator('[class*="st-key-doc_card_"]')
        boxes = [cards.nth(i).bounding_box() for i in range(cards.count())]
        check("document cards fit the screen", all(b["x"] >= 0 and b["x"] + b["width"] <= width + 1 for b in boxes))
    tall_shot(page, f"{prefix}d1_documents", height=4200 if phone else 3000)
    locked.scroll_into_view_if_needed()
    page.screenshot(path=str(OUT / f"{prefix}d2_locked_file.png"))
    password = page.locator('[class*="st-key-doc_password_"] input').first
    password.fill("wrong-password")
    password.press("Enter")  # Streamlit keeps a typed value on Enter; the deal page then reloads every tab
    page.wait_for_timeout(4000)
    page.locator('[class*="st-key-doc_unlock_"] button').first.click()
    page.get_by_text("That password did not open the file").wait_for(timeout=30000)
    page.wait_for_timeout(800)
    check("a wrong password gets a friendly message", page.get_by_text("Check it with the sender").count() == 1)
    upload = page.locator(".st-key-docs_upload")
    upload.scroll_into_view_if_needed()
    page.screenshot(path=str(OUT / f"{prefix}d3_upload_area.png"))
    check("the upload area takes several files", page.locator('.st-key-docs_upload input[type="file"]').get_attribute("multiple") is not None)
    add_empty_deal()
    page.reload()  # a reload starts a new session, so sign in again
    page.get_by_text("Welcome back").wait_for()
    fill_in_sign_in(page)
    page.get_by_role("button", name="Continue with Google").click()
    page.get_by_text("Your projects").wait_for()
    page.wait_for_timeout(1500)
    open_documents_tab(page, "Larkspur Yard", deals_button)
    check("an empty deal says there are no documents yet", page.get_by_text("No documents yet.").count() >= 1)
    no_error_box(page, "on an empty Documents tab")
    page.screenshot(path=str(OUT / f"{prefix}d4_documents_empty.png"))


def check_new_property_and_slides(page, prefix, size="desktop"):
    """The "+" tile and dialog, the slide editor on slide 1 (empty, then with a photo), a text slide, and the
    pencil on the deal header in edit mode, with Renamed / Undo."""
    print(f"New property, slide editor and rename ({size})")
    phone = size == "phone"
    shot = lambda name: page.screenshot(path=str(OUT / f"{prefix}{name}.png"))

    def ok(where):
        no_error_box(page, where)
        check(f"no sideways scrolling {where} ({size})", overflow(page) <= 1, f"{overflow(page)}px")
        if phone:
            small = small_targets(page)
            check(f"every tap target is at least 44px tall {where}", not small, small[:8])

    page.locator(".st-key-bnav_home button" if phone else ".st-key-nav_home_link button").click()
    page.get_by_text("Your projects").wait_for()
    page.wait_for_timeout(1500)
    tile = page.locator(".st-key-proj_add_tile")
    check("the New property card is the last item in the strip", tile.count() == 1 and page.evaluate(
        "() => { const s = document.querySelector('.st-key-project_strip');"
        " return s.lastElementChild.contains(document.querySelector('.st-key-proj_add_tile')); }"))
    check("+ New sits beside the Your projects heading", page.locator(".st-key-add_property_head button:visible").count() == 1)
    page.locator(".st-key-strip_head").scroll_into_view_if_needed()
    page.wait_for_timeout(400)
    if phone:  # swipe to the end
        page.evaluate("() => { const s = document.querySelector('.st-key-project_strip'); s.scrollLeft = s.scrollWidth; }")
    else:  # the arrows scroll all the way to the new card
        for _ in range(12):  # until the right arrow greys out at the end
            arrow = page.locator('[data-strip-scroll="1"]')
            if arrow.is_disabled():
                break
            arrow.click()
            page.wait_for_timeout(450)
        check("the right arrow greys out at the end of the strip", page.locator('[data-strip-scroll="1"]').is_disabled())
    page.wait_for_timeout(900)
    card, tile_box = box(page, '[class*="st-key-proj_card_"]'), box(page, ".st-key-proj_add_tile")
    check("the strip reaches the New property card", 0 <= tile_box["x"] and tile_box["x"] + tile_box["width"] <= page.viewport_size["width"] + 1,
          tile_box)
    check("it is as wide as a project card and about 60% as tall", abs(tile_box["width"] - card["width"]) < 2
          and 0.5 <= tile_box["height"] / card["height"] <= 0.7, (tile_box, card))
    check("it is centred on the row of cards", abs((tile_box["y"] + tile_box["height"] / 2) - (card["y"] + card["height"] / 2)) < 4)
    ok("on Home with the New property card")
    shot("n1_home_plus_tile")
    if phone:
        check("the + is the centre of the bottom bar", page.locator(".st-key-bnav_add button:visible").first.is_visible())
    else:
        check("the + is in the top bar", page.locator(".st-key-nav_add button:visible").first.is_visible())
    page.locator(".st-key-add_property_tile button:visible").first.click()
    page.get_by_role("dialog").get_by_text("Property name").wait_for()
    page.wait_for_timeout(800)
    name = page.locator(".st-key-qa_name input")
    name.fill("Fallowmere Industrial Park (SAMPLE - fictional)")
    name.press("Tab")
    page.get_by_text("Another deal is already called").wait_for()
    check("a name already in use is a warning, not a block", page.locator(".st-key-qa_create button:visible").first.is_enabled())
    name.fill(f"Larkspur Commons {size} (SCREENSHOT TEST - fictional)")
    name.press("Tab")
    page.wait_for_timeout(800)
    ok("with the + dialog open")
    shot("n2_plus_dialog")
    page.locator(".st-key-qa_create button:visible").first.click()
    page.locator(".st-key-om_slide_editor").wait_for(timeout=30000)
    wait_for_teammate(page, timeout=40)
    check("Create opens the new deal on the OM tab, slide 1",
          page.get_by_role("tab", name="OM", exact=True).get_attribute("aria-selected") == "true"
          and page.locator(".slide-need").first.inner_text().startswith("Slide 1 - Cover"),
          page.locator(".slide-need").first.inner_text()[:60])
    check("slide 1 says in plain words what it needs", "add 1 photo (cover photo: exterior or aerial)"
          in page.locator(".slide-need").first.inner_text())
    check("Take photo and Upload photo are big, obvious buttons",
          page.locator('[class*="st-key-om_photo_take_"] button:visible').first.bounding_box()["height"] >= 44
          and page.locator('[class*="st-key-om_photo_upload_"] button:visible').first.bounding_box()["height"] >= 44)
    if phone:
        check("phones get Previous / Next with 'Slide 1 of'", page.locator(".om-step").inner_text().count("Slide 1 of") == 1
              and not page.locator(".st-key-om_slide_list").is_visible())
    else:
        check("the slide list sits left of the editor", box(page, ".st-key-om_slide_list")["x"] < box(page, ".st-key-om_slide_editor")["x"])
    page.locator(".st-key-om_preview_pane img").first.wait_for(timeout=120000)
    page.wait_for_timeout(1000)
    natural = page.evaluate("document.querySelector('.st-key-om_preview_pane img').naturalWidth")
    shown = box(page, ".st-key-om_preview_pane img")["width"]
    check("the slide preview is sharp: at least 2 image pixels per screen pixel (retina)", natural >= 2 * shown, (natural, round(shown)))
    page.locator(".st-key-om_preview_full button").first.click()
    page.locator("img.slide-full").wait_for(timeout=20000)
    page.wait_for_timeout(800)
    full = page.evaluate("document.querySelector('img.slide-full').naturalWidth")
    check("Open full size shows the 200 dpi render itself (2000 px or more)", full >= 2000, full)
    shot("n3c_open_full_size")
    page.keyboard.press("Escape")
    page.wait_for_timeout(800)
    pane, fields = box(page, ".st-key-om_preview_pane"), box(page, ".st-key-om_slide_editor")
    if size == "desktop":
        check("the preview sits beside the fields", pane["x"] > fields["x"] + fields["width"] - 2, (pane, fields))
        check("the selected slide's list item carries its colour", page.locator('[class*="st-key-om_slide_item_on_red_cover"]').count() == 1)
        page.mouse.wheel(0, 700)
        page.wait_for_timeout(800)
        moved = box(page, ".st-key-om_preview_pane")
        check("the preview stays in view while the fields scroll", moved["y"] >= 0 and moved["y"] < page.viewport_size["height"] / 2,
              moved["y"])
        page.mouse.wheel(0, -700)
        page.wait_for_timeout(500)
    else:
        check("the preview sits above the fields", pane["y"] + pane["height"] <= fields["y"] + 2, (pane["y"], fields["y"]))
    page.locator(".st-key-om_stepper").scroll_into_view_if_needed()
    page.wait_for_timeout(500)
    ok("on slide 1 (empty)")
    tall_shot(page, f"{prefix}n3_slide1_empty", height=2600 if phone else 1800)
    if size == "desktop":
        page.locator('[class*="st-key-om_photo_take_"] button:visible').first.click()
        camera = page.locator('[data-testid="stCameraInput"]')
        camera.wait_for(timeout=15000)
        page.wait_for_timeout(2500)
        check("Take photo opens the browser camera (Chrome's fake camera here)", camera.count() == 1)
        camera.scroll_into_view_if_needed()
        shot("n3b_take_photo_camera")
    page.locator('[class*="st-key-om_photo_upload_"] button:visible').first.click()
    chooser = page.locator('[class*="st-key-om_file_photo_hero_"] input[type="file"]')
    chooser.wait_for(state="attached", timeout=15000)
    import io
    from PIL import Image, ImageDraw
    picture = Image.new("RGB", (1600, 900), (120, 150, 170))
    ImageDraw.Draw(picture).rectangle([300, 300, 1300, 800], fill=(232, 230, 222))
    data = io.BytesIO()
    picture.save(data, "JPEG")
    chooser.set_input_files(files=[{"name": "front (sample).jpg", "mimeType": "image/jpeg", "buffer": data.getvalue()}])
    page.get_by_text("Preview: how it will look on the slide").wait_for(timeout=20000)
    page.locator('[class*="st-key-om_photo_save_"] button:visible').first.click()
    page.locator('[class*="st-key-om_photo_replace_"] button:visible').first.wait_for(timeout=20000)
    page.wait_for_timeout(1500)
    check("the placed photo shows its resolution chip and the whole / fill choice", page.locator(".res-chip").count() >= 1
          and page.get_by_text("Show whole photo (default)").count() >= 1)
    check("the photo is on the slide with Replace and Remove", page.locator('[class*="st-key-om_photo_replace_"] button:visible').first.count() == 1
          and page.locator('[class*="st-key-om_photo_remove_"] button:visible').first.count() == 1)
    page.locator('[class*="st-key-om_item_photo_hero"]').scroll_into_view_if_needed()
    page.wait_for_timeout(500)
    ok("on slide 1 with a photo")
    shot("n4_slide1_with_photo")
    if phone:
        for _ in range(4):
            page.locator(".st-key-om_slide_next button:visible").first.click()
            page.wait_for_timeout(1200)
    else:
        page.locator(".st-key-om_slide_btn_offering button:visible").first.click()
        page.wait_for_timeout(1500)
    check("the text slide shows its text box and Draft with AI", page.locator(".om-step").inner_text().startswith("The Offering")
          and page.locator(".st-key-om_slide_draft_btn button:visible").first.count() == 1, page.locator(".om-step").inner_text()[:40])
    page.locator(".st-key-om_stepper").scroll_into_view_if_needed()
    page.wait_for_timeout(500)
    ok("on a text slide")
    tall_shot(page, f"{prefix}n5_text_slide", height=2400 if phone else 1600)

    page.mouse.wheel(0, -20000)
    page.wait_for_timeout(500)
    page.locator('[class*="st-key-rename_btn_header_"] button:visible').first.click()
    field = page.locator('[class*="st-key-rename_name_header_"] input').first
    field.wait_for()
    page.wait_for_timeout(600)
    check("the pencil turns the name into a text box with Save and Cancel", field.is_visible()
          and page.locator('[class*="st-key-rename_save_header_"] button:visible').first.is_visible()
          and page.locator('[class*="st-key-rename_cancel_header_"] button:visible').first.is_visible())
    if phone:
        pencil_ok = all(b.bounding_box()["height"] >= 44 for b in page.locator('[class*="st-key-rename_"] button:visible').all())
        check("rename buttons are at least 44px on a phone", pencil_ok)
    ok("with the deal name in edit mode")
    page.screenshot(path=str(OUT / f"{prefix}n6_header_rename.png"), clip={"x": 0, "y": 0, "width": page.viewport_size["width"],
                                                                         "height": 520 if phone else 420})
    field.press("Escape")
    page.wait_for_timeout(1500)
    check("Esc cancels the rename", page.locator('[class*="st-key-rename_name_header_"] input').count() == 0)
    page.locator('[class*="st-key-rename_btn_header_"] button:visible').first.click()
    field = page.locator('[class*="st-key-rename_name_header_"] input').first
    field.wait_for()
    field.fill(f"Larkspur Commons renamed {size} (SCREENSHOT TEST - fictional)")
    field.press("Enter")
    page.locator(".st-key-rename_undo_bar").wait_for(timeout=15000)
    page.wait_for_timeout(800)
    check("Enter saves and the new name shows in the header and breadcrumb",
          "renamed" in page.locator(".deal-title").inner_text() and "renamed" in page.locator(".crumb .here").inner_text())
    ok("after a rename")
    shot("n7_renamed_undo")
    page.locator(".st-key-rename_undo button:visible").first.click()
    page.get_by_text("Undone").wait_for(timeout=15000)
    for _ in range(20):  # the page arrives in pieces, and the old page's elements linger for a moment
        titles = page.locator(".deal-title")
        if titles.count() == 1 and "renamed" not in titles.inner_text():
            break
        page.wait_for_timeout(500)
    check("one deal header after Undo", page.locator(".deal-title").count() == 1, page.locator(".deal-title").count())
    check("Undo puts the old name back", "renamed" not in page.locator(".deal-title").first.inner_text())


def check_chat(page, prefix, size):
    """The AI Teammate chat card on the Ask AI tab and in the floating dialog: bubbles on the right sides, the
    suggestion chips, the rounded input bar, readable text, nothing wider than the screen. Simulated AI only."""
    print(f"AI chat ({size})")
    phone = size == "phone"
    deals_button = ".st-key-bnav_deals button" if phone else ".st-key-nav_all_deals button"
    page.locator(deals_button).first.click()
    page.get_by_text("Needs your attention").wait_for()
    page.locator('[class*="st-key-deal_card_"]', has_text="Fallowmere").locator("button").first.click()
    page.locator(".deal-title").first.wait_for()
    page.wait_for_timeout(1500)  # let the previous page's elements go
    tab = page.get_by_role("tab", name="Ask AI").last
    tab.scroll_into_view_if_needed()
    tab.click()
    card = page.locator('[class*="st-key-chatcard_"]').first
    card.wait_for()
    page.wait_for_timeout(800)
    check("the Ask AI tab shows the chat card with the forest header", page.locator(".chat-head").first.is_visible())
    page.locator('[class*="st-key-chatchip_"] button:visible', has_text="Which units are flagged").first.click()
    page.locator('[class*="st-key-chatmsg_"][class*="_user"]').first.wait_for(timeout=30000)
    page.locator('[class*="st-key-chatmsg_"][class*="_ai"]', has_text="Unit 110").first.wait_for(timeout=30000)
    page.wait_for_timeout(1200)
    user = box(page, '[class*="st-key-chatmsg_"][class*="_user"]')
    ai = box(page, '[class*="st-key-chatmsg_"][class*="_ai"] >> nth=-1')
    body = box(page, '[class*="st-key-chatbody_"]')
    check("broker bubble on the right, AI bubble on the left", user["x"] + user["width"] > ai["x"] + ai["width"]
          and ai["x"] < user["x"], (user, ai))
    check("bubbles keep inside the card", ai["x"] >= body["x"] - 1 and user["x"] + user["width"] <= body["x"] + body["width"] + 1)
    sizes = page.evaluate("""() => [...document.querySelectorAll('[class*="st-key-chatmsg_"] p')].filter(p => !p.closest('[data-testid="stCaptionContainer"]'))
        .map(p => parseFloat(getComputedStyle(p).fontSize))""")
    check("bubble text is at least 16 px", sizes and min(sizes) >= 16, sizes[:4])
    check("no default chat avatars", page.locator('[data-testid="stChatMessage"]').count() == 0)
    check(f"no sideways scrolling on the Ask AI page ({size})", overflow(page) <= 1, f"{overflow(page)}px")
    no_error_box(page, "on the Ask AI chat")
    card.scroll_into_view_if_needed()
    page.wait_for_timeout(500)
    shot = lambda name: page.screenshot(path=str(OUT / f"{prefix}{name}.png"))
    if not phone:
        shot("c1_ask_ai_page")
    page.locator(".st-key-fab button").click()
    page.get_by_role("dialog").wait_for()
    page.wait_for_timeout(1200)
    dialog = page.get_by_role("dialog")
    check("the dialog has the forest title bar with the gold dot", css(page, 'section[role="dialog"] > h2', "backgroundColor") == "rgb(29, 60, 47)")
    if phone:
        d = box(page, 'section[role="dialog"]')
        check("the chat dialog is full screen on a phone", d["width"] >= page.viewport_size["width"] - 2)
        shot("c3_phone_chat")
        inbar = box(page, 'section[role="dialog"] [class*="st-key-assistant_chatbar_"]')
        check("the input bar is on the screen", inbar["y"] < page.viewport_size["height"], inbar)
    page.locator('section[role="dialog"] [data-testid="stSelectbox"]').first.click()
    page.get_by_role("option", name="All deals").click()
    page.wait_for_timeout(1200)
    field = dialog.locator("textarea").first
    field.fill("Which deals have anomalies?")
    field.press("Enter")
    page.locator('section[role="dialog"] [class*="st-key-assistant_chatmsg_"][class*="_notice"]').first.wait_for(timeout=30000)
    page.wait_for_timeout(1200)
    check("a problem shows as a soft amber bubble", css(page, 'section[role="dialog"] [class*="_notice"]', "backgroundColor") == "rgb(251, 240, 212)")
    check(f"no sideways scrolling with the chat open ({size})", overflow(page) <= 1, f"{overflow(page)}px")
    no_error_box(page, "in the chat dialog")
    shot("c2_floating_dialog" if not phone else "c4_phone_chat_notice")
    page.keyboard.press("Escape")
    page.wait_for_timeout(800)


def run_small(page, size):
    """Phone or tablet checks: nothing wider than the screen, tap targets, text size and a screenshot of each screen."""
    phone = size == "phone"
    prefix = "m" if phone else "t"
    width = page.viewport_size["width"]
    shot = lambda name: page.screenshot(path=str(OUT / f"{prefix}_{name}.png"))
    full = lambda name, height: tall_shot(page, f"{prefix}_{name}", height=height)

    def page_ok(where):
        no_error_box(page, where)
        check(f"no sideways scrolling {where}", overflow(page) <= 1, f"{overflow(page)}px")
        if phone:
            small = small_targets(page)
            check(f"every tap target is at least 44px tall {where}", not small, small[:8])
            tiny = small_text(page)
            check(f"body text is at least 16px {where}", not tiny, tiny[:6])

    page.goto(URL)
    page.get_by_text("Welcome back").wait_for()
    page.wait_for_timeout(1200)
    page_ok("on the login page")
    fill_in_sign_in(page)
    google = page.get_by_role("button", name="Continue with Google")
    if phone:
        card = box(page, ".st-key-login_card")
        check("login stacks: the brand band is above the card", box(page, ".login-left")["y"] < card["y"])
        check("sign-in buttons are full width", google.bounding_box()["width"] >= card["width"] - 60, google.bounding_box())
    full("0_login", 1300)
    google.click()
    page.get_by_text("Your projects").wait_for()
    page.wait_for_timeout(1500)
    page_ok("on Home")
    card = box(page, '[class*="st-key-proj_card_"]')  # projects come first; the New property card is the last swipe
    check("the first project card fits the screen", card["x"] >= 0 and card["x"] + card["width"] <= width + 1, card)
    check("a project card is no wider than the screen", box(page, '[class*="st-key-proj_card_"]')["width"] <= width)
    check("the project strip snaps", css(page, ".st-key-project_strip", "scrollSnapType").startswith("x"))
    bar = box(page, ".st-key-topbar")
    check("the top bar fits the screen and stays fixed", bar["width"] <= width + 1 and css(page, ".st-key-topbar", "position") == "fixed", bar)
    if phone:
        visible = lambda key: page.locator(f".st-key-{key}").first.is_visible()
        bell = page.locator(".st-key-nav_bell button").first.inner_text()
        check("the bell shows its whole count", "…" not in bell and bell.strip()[-1:].isdigit(), bell)
        clipped = page.evaluate("""() => { const b = [...document.querySelectorAll('.st-key-nav_bell button')].find(x => x.getBoundingClientRect().width > 0);
          const box = b && b.querySelector('[data-testid="stMarkdownContainer"]'); return box ? box.scrollWidth - box.clientWidth : 0; }""")
        check("the bell's count is not cut off on screen", clipped <= 1, f"{clipped}px hidden")
        check("phone top bar: logo, gold +, bell and menu", visible("nav_home") and visible("nav_add") and visible("nav_bell")
              and visible("nav_menu") and not visible("nav_all_deals") and not visible("sign_out"))
        page.locator(".st-key-nav_add button:visible").first.click()
        page.get_by_role("dialog").get_by_text("Property name").wait_for()
        check("the gold + in the phone top bar opens New property", page.get_by_role("dialog").count() == 1)
        page.keyboard.press("Escape")
        page.wait_for_timeout(800)
        nav_box = box(page, ".st-key-bottom_nav")
        check("the bottom bar sits at the bottom of the screen", abs(nav_box["y"] + nav_box["height"] - page.viewport_size["height"]) <= 2
              and css(page, ".st-key-bottom_nav", "position") == "fixed", nav_box)
        fab = box(page, ".st-key-fab button")
        check("the AI button sits above the bottom bar", fab["y"] + fab["height"] <= nav_box["y"] - 4, (fab, nav_box))
        labels = [t.split("\n")[-1].strip() for t in page.locator(".st-key-bottom_nav button").all_inner_texts()]
        check("the bottom bar has Home, Deals, + New in the centre, Connections and Settings",
              labels == ["Home", "Deals", "New", "Connections", "Settings"], labels)
        check("the bottom bar shows every label in full", all(page.evaluate(
            "b => b.scrollWidth <= b.clientWidth + 1", b.element_handle()) for b in page.locator(".st-key-bottom_nav button p").all()))
        page.locator(".st-key-nav_menu button").first.click()
        page.get_by_role("button", name="Sign out").last.wait_for()
        page.wait_for_timeout(600)
        shot("8_menu_open")
        check("the menu offers Settings and Sign out", page.locator(".st-key-menu_settings button").is_visible()
              and page.locator(".st-key-menu_sign_out button").is_visible())
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
    else:
        links = [box(page, f".st-key-{key} button:visible") for key in ("nav_home", "nav_home_link", "nav_all_deals",
                                                                         "nav_connections", "nav_add", "nav_bell", "nav_settings", "sign_out")]
        check("every top-bar link is fully on screen", all(l["x"] >= 0 and l["x"] + l["width"] <= width for l in links),
              [round(l["x"] + l["width"]) for l in links])
    shot("h_home")
    full("h_home_full", 5200)

    deals_button = ".st-key-bnav_deals button" if phone else ".st-key-nav_all_deals button"
    page.locator(deals_button).click()
    page.get_by_text("Needs your attention").wait_for()
    page.wait_for_timeout(1200)
    page_ok("on All deals")
    stats = [box(page, f'[class*="st-key-statcard_"] >> nth={i}') for i in range(4)]
    if phone:
        check("stat cards sit two by two", abs(stats[0]["y"] - stats[1]["y"]) < 2 and stats[2]["y"] > stats[0]["y"] + 10,
              [round(s["y"]) for s in stats])
    shot("1_dashboard")
    full("1b_dashboard_full", 2600)

    page.locator('[class*="st-key-deal_card_"]', has_text="Fallowmere").locator("button").first.click()
    page.get_by_text("Extracted fields").wait_for()
    page.wait_for_timeout(1500)
    page_ok("on the deal's Review tab")
    if phone:
        thumb, title = box(page, ".deal-thumb"), box(page, ".deal-title")
        check("the deal header stacks: photo above title", thumb["y"] + thumb["height"] <= title["y"] + 1, (thumb, title))
        grid = box(page, '[data-testid="stDataFrame"]')
        check("the Extracted fields table stays inside the screen", grid["x"] >= 0 and grid["x"] + grid["width"] <= width + 1, grid)
    shot("2_deal_top")
    full("2b_deal_review_full", 7000)
    tabs = page.get_by_role("tab")
    check("all six tabs can be reached", tabs.count() == 6)
    om_tab = page.get_by_role("tab", name="OM", exact=True)
    om_tab.scroll_into_view_if_needed()
    om_tab.click()
    page.locator(".st-key-om_bar").wait_for()
    wait_for_teammate(page)
    page_ok("on the OM tab")
    tab_box, list_box = box(page, '[role="tab"][aria-selected="true"]'), box(page, '[role="tablist"]')
    check("the selected tab is kept in view", tab_box["x"] >= list_box["x"] - 1 and tab_box["x"] + tab_box["width"] <= list_box["x"] + list_box["width"] + 1,
          (tab_box, list_box))
    full("3_om_slides", 3000)
    page.locator(".st-key-om_view button", has_text="Checklist").first.click()
    page.wait_for_timeout(1500)
    page_ok("on the OM checklist")
    full("3b_om_checklist", 4200)
    for view, name in (("Pricing", "3c_om_pricing"), ("Client", "3d_om_client"), ("Whole deck", "3e_om_whole_deck")):
        page.locator(".st-key-om_view button", has_text=view).first.click()
        page.wait_for_timeout(1500)
        page_ok(f"on the OM {view} view")
        full(name, 2600)

    ask = page.get_by_role("tab", name="Ask AI")
    ask.scroll_into_view_if_needed()
    ask.click()
    page.get_by_text("Web search: coming in a later step.").first.wait_for()
    page.wait_for_timeout(800)
    page_ok("on the Ask AI tab")
    shot("4_ask_ai")

    page.locator(".st-key-fab button").click()
    page.get_by_role("dialog").get_by_text("Ask about", exact=True).wait_for()
    page.wait_for_timeout(1000)
    page_ok("with the AI chat open")
    if phone:
        dialog = box(page, 'section[role="dialog"]')
        check("the AI chat is full screen", dialog["width"] >= width - 2 and dialog["height"] >= page.viewport_size["height"] - 2, dialog)
        close = page.get_by_role("dialog").get_by_role("button", name="Close")
        check("the chat has a clear close button", close.is_visible() and close.bounding_box()["height"] >= 44)
    shot("5_ai_chat")
    page.keyboard.press("Escape")
    page.wait_for_timeout(1000)

    page.locator(".st-key-bnav_connections button" if phone else ".st-key-nav_connections button").click()
    page.get_by_role("heading", name="Connections").wait_for()
    page.wait_for_timeout(1000)
    page_ok("on the Connections page")
    shot("6_connections")

    page.locator(deals_button).click()
    page.get_by_text("Needs your attention").wait_for()
    page.locator(".st-key-new_deal button").click()
    page.get_by_role("dialog").get_by_text("How do you want to start?").wait_for()
    page.wait_for_timeout(1000)
    page_ok("with the New deal dialog open")
    shot("7_new_deal")
    page.keyboard.press("Escape")
    page.wait_for_timeout(800)
    check_documents(page, f"{prefix}_", size)
    check_new_property_and_slides(page, f"{prefix}_", size)
    check_chat(page, f"{prefix}_", size)


def main():
    global FAKE_MICROPHONE
    engine = sys.argv[1] if len(sys.argv) > 1 else "chrome"
    FAKE_MICROPHONE = engine == "chrome"
    OUT.mkdir(exist_ok=True)
    log_path = OUT / "streamlit.log"
    app = start_app(log_path)
    try:
        with sync_playwright() as p:
            if engine in ("mobile", "phone", "tablet"):
                size = "tablet" if engine == "tablet" else "phone"
                viewport = {"width": 820, "height": 1180} if size == "tablet" else {"width": 390, "height": 844}
                browser = p.chromium.launch(channel="chrome")
                page = browser.new_page(viewport=viewport, is_mobile=True, has_touch=True)
                page.set_default_timeout(15000)
                run_small(page, size)
                browser.close()
                return finish(log_path, app)
            if engine == "webkit":
                browser = p.webkit.launch()
                page = browser.new_page(viewport={"width": 1440, "height": 900})
            else:
                browser = p.chromium.launch(channel="chrome", args=[
                    "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
                context = browser.new_context(viewport={"width": 1440, "height": 900}, permissions=["microphone", "camera"])
                page = context.new_page()
            page.set_default_timeout(15000)
            run(page, "" if engine == "chrome" else f"_{engine}")
            browser.close()
    finally:
        if app.poll() is None:
            app.terminate()
            app.wait(timeout=10)
    return finish(log_path, app)


def finish(log_path, app):
    if app.poll() is None:
        app.terminate()
        app.wait(timeout=10)
    log = log_path.read_text()
    print("Streamlit log")
    check("no traceback in the Streamlit output", "Traceback" not in log and "Error" not in log,
          [line for line in log.splitlines() if "Error" in line][:3])
    print(f"\n{'ALL CHECKS PASSED' if not problems else 'PROBLEMS: ' + ', '.join(problems)}. Screenshots are in {OUT}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
