"""The three roles in the running app (Streamlit AppTest): menus, pages, links, the role switch and memos.

Every page and deal tab is checked however the person gets there: a menu, a link, or the session's own page.
No Gemini: any attempt to reach it fails the test.
"""

from unittest import mock

from streamlit.testing.v1 import AppTest

import db
import seed
from app import access
from services import employees, gemini, memos
from tests.signing_in import fill_in, sign_in
from tests.test_app import APP, AppTestCase

ANALYST_PAGE = "This is available to analysts"


class RoleCase(AppTestCase):
    def setUp(self):
        super().setUp()
        seed.seed(self.db_path)  # these tests change accounts, so each starts fresh
        patcher = mock.patch.object(gemini, "get_client", side_effect=AssertionError("Gemini must not be called"))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.people = {p["name"].split()[0]: p for p in employees.directory()}

    def start(self, person, **link):
        self.app = AppTest.from_file(APP, default_timeout=20)
        for name, value in link.items():
            self.app.query_params[name] = str(value)
        self.app.run()
        sign_in(self.app, person)
        self.ok()

    def ok(self):
        self.assertFalse(self.app.exception, [e.value for e in self.app.exception])

    def click(self, key):
        self.app.button(key=key).click().run()
        self.ok()

    def go(self, page, **state):
        """Put the session straight on a page, as if every button had been got round."""
        self.app.session_state["page"] = page
        for name, value in state.items():
            self.app.session_state[name] = value
        self.app.run()
        self.ok()

    def keys(self):
        return {b.key for b in self.app.button}

    def menu(self, prefix="nav_"):
        return [b.label for b in self.app.button if b.key and b.key.startswith(prefix)]

    def headers(self):
        return [h.value for h in self.app.header]

    def rows(self, sql, params=()):
        conn = db.get_connection(self.db_path)
        try:
            return [dict(row) for row in conn.execute(sql, params)]
        finally:
            conn.close()


class TestSigningIn(RoleCase):
    def attempt(self, *details):
        self.app = AppTest.from_file(APP, default_timeout=20).run()
        fill_in(self.app, *details)
        self.ok()
        return self.app.error[0].value if self.app.error else None

    def test_a_wrong_broker_id_and_email_show_a_clear_error_and_do_not_sign_in(self):
        error = self.attempt("Analyst", "riley.analyst@example.com", "BRK-1002")
        self.assertEqual(error, employees.PAIR_ERROR)
        self.assertNotIn("user", self.app.session_state)
        self.assertEqual(self.app.text_input(key="login_email").value, "riley.analyst@example.com")  # still there to fix

    def test_a_disabled_account_cannot_sign_in(self):
        employees.set_status(self.people["Avery"]["id"], "Disabled")
        self.assertEqual(self.attempt("Broker", "demo.broker@example.com"), employees.DISABLED_ERROR)
        self.assertNotIn("user", self.app.session_state)

    def test_a_sample_person_fills_in_the_form_but_does_not_sign_in(self):
        self.app.button(key="login_role_analyst").click().run()
        self.app.button(key="login_sample_0").click().run()
        self.assertEqual((self.app.text_input(key="login_email").value, self.app.text_input(key="login_broker_id").value),
                         ("riley.analyst@example.com", "BRK-1001"))
        self.assertNotIn("user", self.app.session_state)
        self.app.button(key="login_role_broker").click().run()  # another role starts empty
        self.assertEqual(self.app.text_input(key="login_email").value, "")

    def test_disabling_someone_signs_them_out_at_their_next_click(self):
        self.start("analyst")
        employees.set_status(self.people["Riley"]["id"], "Disabled")
        self.click("nav_all_deals")
        self.assertNotIn("user", self.app.session_state)
        self.assertEqual(self.app.warning[0].value, access.SIGNED_OUT)

    def test_moving_an_analyst_drops_everything_about_the_old_broker(self):
        self.start("analyst")
        self.open_deal("fallowmere")
        self.app.session_state["chat_all"] = [{"role": "user", "text": "About Fallowmere"}]
        employees.set_access(self.people["Riley"]["id"], ("Analyst",), self.people["Jules"]["id"])
        self.app.run()
        self.ok()
        self.assertEqual(self.app.session_state["page"], "home")
        self.assertNotIn("chat_all", self.app.session_state)
        text = self.page_text()
        self.assertNotIn("Fallowmere", text)
        self.assertIn(f"open_project_{self.larkmoor()}", self.keys())

    def larkmoor(self):
        return self.rows("SELECT id FROM deals WHERE name LIKE 'Larkmoor%'")[0]["id"]


class TestAdministrator(RoleCase):
    def setUp(self):
        super().setUp()
        self.start("admin")

    def test_the_menu_has_three_pages_and_nothing_else(self):
        self.assertEqual(self.menu(), ["CBRE AI Teammate", "Employees", "Add employee", "Access log"])
        self.assertEqual(self.menu("bnav_"), ["Employees", "Add employee", "Access log"])
        self.assertFalse({"nav_add", "nav_bell", "nav_settings", "menu_settings", "open_assistant"} & self.keys())
        self.assertEqual(self.headers(), ["CBRE Employee Directory"])
        self.click("nav_home")
        self.assertEqual(self.app.session_state["page"], "employees")

    def test_no_deal_page_opens_and_no_deal_content_shows(self):
        for page in ("deal", "home", "dashboard", "connections", "settings", "memos"):
            with self.subTest(page):
                self.go(page, deal_id=self.deals["fallowmere"], deal_tabs="OM")
                self.assertTrue(self.headers()[0].startswith("This is available to"))
                text = self.page_text()
                self.assertIn("Deals, documents, financials and OMs are not shown here", text)
                for name in ("Fallowmere", "Brindlewick", "Vantor"):
                    self.assertNotIn(name, text)
        for dialog in ("assistant", "new_deal", "quick_add"):
            self.go("employees", open_dialog=dialog)
            self.assertFalse({"qa_create", "nd_create_upload"} & self.keys())

    def test_a_link_to_a_deal_lands_on_the_polite_page(self):
        self.start("admin", deal=self.deals["fallowmere"], tab="documents")
        self.assertEqual(self.headers(), ["This is available to brokers and analysts"])
        self.assertNotIn("Fallowmere", self.page_text())
        self.click("na_home")
        self.assertEqual(self.headers(), ["CBRE Employee Directory"])

    def test_the_directory_lists_everyone_and_filters(self):
        text = self.page_text()
        for expected in ("Showing 29 of 29 employees", "people and access", "cannot see deals", "Avery Sample", "BRK-1001",
                         "Avery Sample<small>BRK-1001</small>", "Themselves", "Disabled"):
            self.assertIn(expected, text)
        self.app.text_input(key="emp_search").set_value("riley").run()
        self.assertIn("Showing 1 of 29 employees", self.page_text())
        self.app.text_input(key="emp_search").set_value("")
        self.app.selectbox(key="emp_role").set_value("Administrator").run()
        self.assertIn("Showing 3 of 29 employees", self.page_text())
        self.app.selectbox(key="emp_office").set_value("Dallas")
        self.app.selectbox(key="emp_status").set_value("Disabled").run()
        self.assertIn("Nobody matches", self.app.info[0].value)

    def test_adding_a_broker_shows_the_new_broker_id(self):
        self.click("nav_add_employee")
        self.assertTrue(self.app.button(key="add_create").disabled)
        self.app.text_input(key="add_name_0").set_value("Test Broker (SAMPLE)")
        self.app.text_input(key="add_email_0").set_value("test.broker@example.com")
        self.app.selectbox(key="add_role_0").set_value("Broker").run()
        self.click("add_create")
        self.assertIn("Choose an office", self.app.error[0].value)
        self.assertEqual(self.app.text_input(key="add_name_0").value, "Test Broker (SAMPLE)")  # nothing typed is lost
        self.app.selectbox(key="add_office_0").set_value("Dallas")
        self.click("add_create")
        code = self.rows("SELECT broker_id FROM employees WHERE email = 'test.broker@example.com'")[0]["broker_id"]
        self.assertIn(code, self.app.success[0].value)
        self.assertEqual(self.app.text_input(key="add_name_1").value, "")
        self.click("nav_access_log")
        self.assertIn("Test Broker (SAMPLE)", self.page_text())
        self.assertIn("by Morgan Admin (SAMPLE)", self.page_text())

    def test_adding_an_analyst_needs_the_broker_they_work_for(self):
        self.click("nav_add_employee")
        self.app.text_input(key="add_name_0").set_value("Test Analyst (SAMPLE)")
        self.app.text_input(key="add_email_0").set_value("test.analyst@example.com")
        self.app.selectbox(key="add_office_0").set_value("Dallas")
        self.app.selectbox(key="add_role_0").set_value("Analyst").run()
        self.click("add_create")
        self.assertIn("Choose the broker", self.app.error[0].value)
        self.app.selectbox(key="add_works_for_0").set_value(self.people["Avery"]["id"])
        self.click("add_create")
        self.assertEqual(self.rows("SELECT works_for_broker_id AS boss FROM employees WHERE email = 'test.analyst@example.com'"),
                         [{"boss": self.people["Avery"]["id"]}])

    def test_manage_disables_re_enables_and_reassigns(self):
        riley = self.people["Riley"]["id"]
        self.click(f"emp_manage_{riley}")
        self.click("manage_disable")
        self.assertEqual(self.rows("SELECT status FROM employees WHERE id = ?", (riley,)), [{"status": "Disabled"}])
        self.click("manage_enable")
        box = next(s for s in self.app.selectbox if s.key.startswith("manage_works_for_"))
        self.assertEqual(box.value, self.people["Avery"]["id"])
        box.set_value(self.people["Jules"]["id"])
        self.click("manage_save")
        self.assertIn("Works for: Avery Sample → Jules Dual (SAMPLE)", self.app.success[0].value)
        log = self.rows("SELECT action, actor_name FROM access_log WHERE employee_id = ? ORDER BY id DESC LIMIT 3", (riley,))
        self.assertEqual([r["action"] for r in log], ["Analyst reassigned", "Account re-enabled", "Account disabled"])
        self.assertEqual({r["actor_name"] for r in log}, {"Morgan Admin (SAMPLE)"})

    def test_your_own_account_cannot_be_changed(self):
        self.click(f"emp_manage_{self.people['Morgan']['id']}")
        self.assertIn("your own account", self.app.info[0].value)
        self.assertFalse({"manage_save", "manage_disable"} & self.keys())


class TestBroker(RoleCase):
    def setUp(self):
        super().setUp()
        self.start("broker")

    def test_the_menu_and_home_are_short(self):
        self.assertEqual([label for label in self.menu() if not label.isdigit()],
                         ["CBRE AI Teammate", "Home", "Memos", "Connections", "New property", "Avery Sample"])
        self.assertEqual(self.menu("bnav_"), ["Home", "Memos", "New", "Connections", "Settings"])
        self.assertNotIn("open_assistant", self.keys())
        text = self.page_text()
        for expected in ("Your projects", "Notifications", "Messages", "Today", "SIMULATED", "Sample", "OM complete",
                         "2 of 2 documents read", "0 of 1 flags resolved"):
            self.assertIn(expected, text)
        for hidden in ("has not been read yet", "is waiting for your review", "Waiting on you", "Larkmoor"):
            self.assertNotIn(hidden, text)
        self.assertFalse(any(key and key.startswith("feedbtn_review_flag") for key in self.keys()))

    def test_a_deal_has_only_two_tabs_with_its_name_progress_and_pencil(self):
        for name, deal_id in self.deals.items():
            with self.subTest(name):
                self.click("nav_home")
                self.click(f"open_project_{deal_id}")
                self.assertEqual([tab.label for tab in self.app.tabs], ["OM", "Recommendations"])
                self.assertIn(f"rename_btn_header_{deal_id}", self.keys())
                text = self.page_text()
                self.assertIn('<div class="deal-title">', text)
                self.assertIn("OM complete", text)
                for hidden in ("Extracted fields", "What we read", "Draft pricing narrative"):
                    self.assertNotIn(hidden, text)

    def test_links_to_analyst_tabs_land_on_the_polite_page(self):
        for tab in ("review", "documents", "data", "ask-ai"):
            with self.subTest(tab):
                self.start("broker", deal=self.deals["fallowmere"], tab=tab)
                self.assertEqual(self.headers(), [ANALYST_PAGE])
                self.assertEqual(len(self.app.tabs), 0)
                self.assertIn("Riley Analyst (SAMPLE)", self.page_text())
                self.assertNotIn("Vantor", self.page_text())  # a tenant's name
        self.click("na_open_om")
        self.assertEqual([tab.label for tab in self.app.tabs], ["OM", "Recommendations"])

    def test_links_to_their_own_tabs_and_to_analyst_or_admin_pages(self):
        for tab, label in (("om", "OM"), ("recommendations", "Recommendations")):
            self.start("broker", deal=self.deals["fallowmere"], tab=tab)
            self.assertEqual(self.app.session_state["deal_tabs"], label)
        for page, header in (("dashboard", ANALYST_PAGE), ("employees", "This is available to administrators"),
                             ("access_log", "This is available to administrators")):
            self.start("broker", page=page)
            self.assertEqual(self.headers(), [header])
            self.assertNotIn("Larkmoor", self.page_text())

    def test_another_brokers_deal_and_broken_links_show_nothing(self):
        other = self.rows("SELECT id FROM deals WHERE name LIKE 'Larkmoor%'")[0]["id"]
        for deal in (other, 99999):
            self.start("broker", deal=deal, tab="om")
            self.assertEqual(self.app.warning[0].value, "That deal could not be found.")
            self.assertNotIn("Larkmoor", self.page_text())
        for link in ({"deal": "1 OR 1=1"}, {"deal": "²"}, {"page": "nope"}, {"page": "deal"}):
            self.start("broker", **link)
            self.assertEqual(self.app.session_state["page"], "home")

    def test_a_flag_opens_recommendations(self):
        flag = self.rows("SELECT id FROM flags WHERE status = 'open'")[0]["id"]
        self.click(f"feedbtn_open_recommendations_flag_{flag}")
        self.assertEqual(self.app.session_state["deal_tabs"], "Recommendations")
        self.assertIn("AI suggestions. A person decides.", self.page_text())

    def test_the_analysts_work_shows_as_progress(self):
        from services import corrections
        flag = self.rows("SELECT id FROM flags WHERE status = 'open'")[0]["id"]
        corrections.confirm_flag(flag, "Other", "Checked the lease.", "Riley Analyst (SAMPLE)", self.db_path)
        self.app.run()
        self.assertIn("2 of 2 documents read · 1 of 1 flags resolved", self.page_text())

    def test_connecting_and_disconnecting_an_app_changes_the_messages(self):
        self.click("nav_connections")
        text = self.page_text()
        self.assertIn("SIMULATED", text)
        self.assertFalse(any(t.key and t.key.startswith("switch_") for t in self.app.toggle))  # app-wide: the analyst's
        self.click("app_on_demo_costar")
        self.click("app_off_demo_linkedin")
        self.click("nav_home")
        self.assertIn("CoStar: Made-up alert", self.page_text())
        self.assertNotIn("LinkedIn: Made-up", self.page_text())

    def test_adding_a_property_offers_no_document_upload(self):
        self.click("nav_add")
        self.assertIn("qa_create", self.keys())
        self.assertNotIn("qa_more", self.keys())


class TestAnalyst(RoleCase):
    def test_every_screen_for_their_brokers_deals_only(self):
        self.start("analyst")
        self.assertEqual([label for label in self.menu() if not label.isdigit()],
                         ["CBRE AI Teammate", "Home", "All deals", "Connections", "New property", "Riley Analyst (SAMPLE)"])
        self.assertIn("open_assistant", self.keys())
        self.click("nav_all_deals")
        opened = {int(k.removeprefix("open_deal_")) for k in self.keys() if k.startswith("open_deal_")}
        self.assertEqual(opened, set(self.deals.values()))
        self.assertNotIn("Larkmoor", self.page_text())
        self.open_deal("fallowmere")
        self.assertEqual([tab.label.split(" :")[0] for tab in self.app.tabs],
                         ["Review", "Documents", "Data", "Recommendations", "OM", ":material/auto_awesome: Ask AI"])

    def test_another_brokers_deal_memos_and_admin_pages_are_closed(self):
        other = self.rows("SELECT id FROM deals WHERE name LIKE 'Larkmoor%'")[0]["id"]
        self.start("analyst", deal=other, tab="review")
        self.assertEqual(self.app.warning[0].value, "That deal could not be found.")
        for page, header in (("memos", "This is available to brokers"), ("employees", "This is available to administrators"),
                             ("add_employee", "This is available to administrators")):
            self.go(page)
            self.assertEqual(self.headers(), [header])

    def test_a_link_opens_the_right_tab(self):
        self.start("analyst", deal=self.deals["fallowmere"], tab="documents")
        self.assertTrue(self.app.session_state["deal_tabs"].startswith("Documents"))

    def test_settings_show_the_brokers_contact_details(self):
        self.start("analyst")
        self.click("nav_settings")
        self.assertIn("You work for Avery Sample", self.page_text())
        self.assertEqual(self.app.text_input(key="settings_title").value, "Senior Vice President (sample)")
        self.app.text_input(key="settings_phone").set_value("(555) 010-0155")
        self.click("settings_save")
        self.assertEqual(self.rows("SELECT phone FROM employees WHERE name = 'Avery Sample'"), [{"phone": "(555) 010-0155"}])


class TestNoticesKeepTheirPlace(RoleCase):
    def test_a_message_never_moves_the_page_below_it(self):
        """If the page moves, the browser can keep a deal's old tabs on the next page (seen in a real browser)."""
        def layout():
            return [(index, getattr(block, "type", None)) for index, block in self.app.main.children.items()]
        self.start("analyst")
        self.open_deal("fallowmere")
        before = layout()
        self.app.session_state["rename_undone"] = "Undone: property name put back."
        self.app.session_state["access_notice"] = "A notice"
        self.app.run()
        self.ok()
        self.assertEqual({"Undone: property name put back.", "A notice"} - {i.value for i in self.app.info}, set())
        self.assertEqual(layout(), before)


class TestOnePersonTwoRoles(RoleCase):
    def larkmoor(self):
        return self.rows("SELECT id FROM deals WHERE name LIKE 'Larkmoor%'")[0]["id"]

    def test_only_someone_with_both_roles_gets_the_switcher(self):
        for person in ("broker", "analyst", "admin"):
            self.start(person)
            self.assertFalse({"view_as_broker", "view_as_analyst"} & self.keys())
        self.start("dual_broker")
        self.assertIn("Viewing as:", self.page_text())
        self.assertEqual(self.app.button(key="view_as_broker").proto.type, "primary")

    def test_switching_changes_the_menu_home_and_deal_tabs_at_once(self):
        self.start("dual_broker")
        self.assertIn("Notifications", self.page_text())
        self.click(f"open_project_{self.larkmoor()}")
        self.assertEqual([tab.label for tab in self.app.tabs], ["OM", "Recommendations"])
        self.click("view_as_analyst")
        self.assertEqual(self.app.button(key="view_as_analyst").proto.type, "primary")
        self.assertIn("nav_all_deals", self.keys())
        self.assertNotIn("nav_memos", self.keys())
        self.assertEqual(len(self.app.tabs), 6)  # still on the same deal
        self.assertEqual(self.app.session_state["deal_id"], self.larkmoor())
        self.click("nav_home")  # the choice is remembered from page to page
        self.assertIn("What needs you", self.page_text())
        self.click("nav_all_deals")
        self.click("view_as_broker")  # brokers do not have All deals, so this goes Home
        self.assertEqual(self.app.session_state["page"], "home")
        self.assertIn("nav_memos", self.keys())

    def test_the_polite_page_offers_the_other_view(self):
        self.start("dual_broker", deal=self.larkmoor(), tab="review")
        self.assertEqual(self.headers(), [ANALYST_PAGE])
        self.click("na_switch")
        self.assertEqual(len(self.app.tabs), 6)

    def test_working_for_another_broker_never_carries_a_deal_across(self):
        jules = self.people["Jules"]["id"]
        employees.set_access(jules, ("Broker", "Analyst"), self.people["Avery"]["id"])
        self.start("dual_broker", deal=self.larkmoor())
        self.click("view_as_analyst")
        self.assertEqual(self.app.session_state["page"], "home")
        self.assertNotIn("deal_id", self.app.session_state)
        self.assertIn(f"open_project_{self.deals['fallowmere']}", self.keys())
        self.assertNotIn(f"open_project_{self.larkmoor()}", self.keys())

    def test_losing_a_role_moves_them_to_the_one_they_still_have(self):
        self.start("dual_analyst")
        employees.set_access(self.people["Jules"]["id"], ("Broker",))
        self.click("nav_all_deals")
        self.assertEqual((self.app.session_state["user"]["role"], self.app.session_state["page"]), ("Broker", "home"))
        self.assertNotIn("view_as_analyst", self.keys())


class TestMemosPage(RoleCase):
    def setUp(self):
        super().setUp()
        self.start("broker")
        self.click("nav_memos")

    def saved(self):
        return self.rows("SELECT * FROM memos ORDER BY id")

    def new_memo(self, title="Monday notes", body="- Called Dana about the roof"):
        self.click("memo_new")
        self.app.text_input(key="memo_title").set_value(title)
        self.app.text_area(key="memo_body").set_value(body).run()

    def test_create_search_edit_and_delete(self):
        self.new_memo()
        self.assertEqual(self.saved(), [])
        self.click("memo_save")
        memo = self.saved()[0]
        self.assertEqual((memo["title"], memo["kind"], memo["employee_id"]), ("Monday notes", "Daily", self.people["Avery"]["id"]))
        self.app.text_input(key="memo_search").set_value("nothing like this").run()
        self.assertIn("No memos match", self.app.info[0].value)
        self.app.text_input(key="memo_search").set_value("dana roof").run()
        self.click(f"memo_edit_{memo['id']}")
        self.assertEqual(self.app.text_area(key="memo_body").value, "- Called Dana about the roof")
        self.app.selectbox(key="memo_deal").set_value(self.deals["fallowmere"])
        self.app.text_input(key="memo_title").set_value("Changed title").run()
        self.click("memo_save")
        self.assertEqual([(m["title"], m["deal_id"]) for m in self.saved()], [("Changed title", self.deals["fallowmere"])])
        self.click(f"memo_delete_{memo['id']}")
        self.assertEqual(len(self.saved()), 1)  # it asks first
        self.click(f"memo_no_{memo['id']}")
        self.click(f"memo_delete_{memo['id']}")
        self.click(f"memo_yes_{memo['id']}")
        self.assertEqual(self.saved(), [])

    def test_a_meeting_memo_starts_from_the_meeting_on_home(self):
        meeting = self.rows("SELECT id, deal_id FROM meetings WHERE title = 'Pricing review'")[0]
        self.click("nav_home")
        self.click(f"feedbtn_write_memo_meeting_{meeting['id']}")
        self.assertEqual(self.app.session_state["page"], "memos")
        self.assertEqual(self.app.text_input(key="memo_title").value, "Pricing review with Dana Reyes")
        self.app.text_area(key="memo_body").set_value("- Agreed next steps").run()
        self.click("memo_save")
        memo = self.saved()[0]
        self.assertEqual((memo["kind"], memo["meeting_id"], memo["deal_id"]), ("Meeting", meeting["id"], meeting["deal_id"]))

    def test_a_meeting_memo_needs_a_meeting_and_keeps_what_was_typed(self):
        self.new_memo()
        self.app.button_group(key="memo_kind").set_value("Meeting").run()
        self.click("memo_save")
        self.assertIn("Choose the meeting", self.app.error[0].value)
        self.assertEqual(self.app.text_area(key="memo_body").value, "- Called Dana about the roof")
        self.assertEqual(self.saved(), [])

    def test_the_tidied_draft_is_accepted_or_discarded_and_only_save_saves(self):
        tidied = {"text": "- Call Dana\n\n**Action items**\n\n- Check the roof", "removed": 1}
        with mock.patch.object(memos, "tidy", return_value=tidied) as tidy:
            self.new_memo(body="call dana, check roof")
            self.assertEqual(tidy.call_count, 0)  # typing never calls it
            self.click("memo_tidy")
            self.assertIn("AI-drafted from your notes", self.page_text())
            self.assertIn("1 line was left out", self.app.warning[0].value)
            self.click("memo_discard")
            self.assertEqual(self.app.text_area(key="memo_body").value, "call dana, check roof")
            self.click("memo_tidy")
            self.click("memo_accept")
            self.assertEqual(self.app.text_area(key="memo_body").value, tidied["text"])
            self.assertEqual(self.saved(), [])
            self.click("memo_save")
            self.assertEqual(self.saved()[0]["body"], tidied["text"])
            self.assertEqual(tidy.call_count, 2)  # one per click, none from anything else

    def test_ai_problems_are_plain_messages_and_the_notes_stay(self):
        for error, expected in ((gemini.GeminiQuotaError("Resets soon."), "daily quota is used up"),
                                (gemini.RateLimited("You have used your 6 AI requests."), "You have used your 6"),
                                (RuntimeError("boom"), "couldn't tidy")):
            with self.subTest(expected), mock.patch.object(memos, "tidy", side_effect=error):
                self.new_memo(body="my notes")
                self.click("memo_tidy")
                self.assertIn(expected, self.app.warning[0].value)
                self.assertNotIn("boom", self.app.warning[0].value)
                self.assertEqual(self.app.text_area(key="memo_body").value, "my notes")
                self.click("memo_cancel")
