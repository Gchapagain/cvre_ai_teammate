"""Accounts: prototype sign-in, the Administrator's changes, the access log, and the role checks on services."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import db
import seed
from services import (briefs, connections, correction_ai, corrections, deals, documents, drafting, employees, memos,
                      new_deal, notifications, om_assets, om_autopilot, om_drafting, om_export, om_interview, om_slots,
                      permissions, pipeline, qa, recommendations, research, transcribe)
from services.permissions import ADMIN, ANALYST, BROKER


class EmployeeCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db_path = Path(tmp.name) / "people.db"
        self.deals = seed.seed(self.db_path)
        patcher = mock.patch.object(db, "DB_PATH", self.db_path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.people = {p["name"].split()[0]: p for p in employees.directory()}

    def id(self, name):
        return self.people[name]["id"]

    def person(self, name):
        return next(p for p in employees.directory() if p["id"] == self.id(name))

    def acting_as(self, name, role):
        """Run as a signed-in person, the way the app does."""
        return mock.patch.object(permissions, "current", lambda: permissions.actor_for(self.id(name), role))

    def deal_of(self, name):
        conn = db.get_connection()
        try:
            return conn.execute("SELECT id FROM deals WHERE owner_id = ? ORDER BY id", (self.id(name),)).fetchone()["id"]
        finally:
            conn.close()

    def refused(self, role, email, broker_id=""):
        with self.assertRaises(employees.SignInError) as caught:
            employees.sign_in(role, email, broker_id)
        return str(caught.exception)


class TestSignIn(EmployeeCase):
    def test_each_role_signs_in_and_sees_the_right_brokers_deals(self):
        for role, email, code, owner in (
                (ADMIN, "morgan.admin@example.com", "", None), (BROKER, "demo.broker@example.com", "", "Avery"),
                (ANALYST, "riley.analyst@example.com", "BRK-1001", "Avery"), (BROKER, "jules.dual@example.com", "", "Jules"),
                (ANALYST, "jules.dual@example.com", "BRK-1002", "Jules")):
            with self.subTest(role=role, email=email):
                user = employees.sign_in(role, email, code)
                self.assertEqual((user["role"], user["owner_id"]), (role, self.id(owner) if owner else None))

    def test_capitals_and_spaces_do_not_matter(self):
        self.assertEqual(employees.sign_in(ANALYST, " Riley.Analyst@Example.com ", " brk-1001 ")["id"], self.id("Riley"))

    def test_a_broker_id_and_email_that_do_not_match_are_refused(self):
        for email, code in (("riley.analyst@example.com", "BRK-1002"), ("riley.analyst@example.com", "BRK-9999"),
                            ("nobody@example.com", "BRK-1001"), ("demo.broker@example.com", "BRK-1001"),
                            ("jules.dual@example.com", "BRK-1001")):
            with self.subTest(email=email, code=code):
                self.assertEqual(self.refused(ANALYST, email, code), employees.PAIR_ERROR)
        self.assertIn("Enter the Broker ID", self.refused(ANALYST, "riley.analyst@example.com"))

    def test_nobody_can_sign_in_with_a_role_they_do_not_have(self):
        for role, email in ((ADMIN, "demo.broker@example.com"), (BROKER, "riley.analyst@example.com"),
                            (BROKER, "morgan.admin@example.com"), (ADMIN, "jules.dual@example.com")):
            with self.subTest(role=role, email=email):
                self.assertIn(f"No {role} account uses that email", self.refused(role, email))
        self.assertIn("Choose Administrator", self.refused(None, "demo.broker@example.com"))

    def test_a_disabled_account_cannot_sign_in_until_it_is_turned_back_on(self):
        for name, role, email, code in (("Avery", BROKER, "demo.broker@example.com", ""),
                                        ("Riley", ANALYST, "riley.analyst@example.com", "BRK-1001")):
            with self.subTest(name):
                employees.set_status(self.id(name), "Disabled")
                self.assertEqual(self.refused(role, email, code), employees.DISABLED_ERROR)
                self.assertIsNone(employees.session_user(self.id(name), role))
                employees.set_status(self.id(name), "Active")
                self.assertTrue(employees.sign_in(role, email, code))

    def test_an_analyst_cannot_sign_in_while_their_broker_is_disabled(self):
        employees.set_status(self.id("Avery"), "Disabled")
        self.assertIn("no longer has an active account", self.refused(ANALYST, "riley.analyst@example.com", "BRK-1001"))
        self.assertIsNone(employees.session_user(self.id("Riley"), ANALYST))

    def test_sign_ins_are_logged_but_never_what_a_stranger_typed(self):
        employees.sign_in(BROKER, "demo.broker@example.com")
        self.refused(BROKER, "riley.analyst@example.com")
        self.refused(BROKER, "my-secret-password@nowhere.example")
        self.assertEqual([(r["action"], r["employee_name"]) for r in employees.log_rows()[:2]],
                         [("Sign-in refused", "Riley Analyst (SAMPLE)"), ("Signed in", "Avery Sample")])
        self.assertNotIn("secret", str(employees.log_rows()))


class TestAccountChanges(EmployeeCase):
    def add(self, **changes):
        values = {"name": "Test Person (SAMPLE)", "email": "test.person@example.com", "roles": (BROKER,),
                  "office": "Dallas", **changes}
        return employees.add(**values)

    def test_brokers_get_the_next_id_and_ids_are_never_reused(self):
        highest = max(p["broker_id"] for p in employees.directory() if p["broker_id"])
        first = self.add()
        self.assertEqual(int(first["broker_id"][4:]), int(highest[4:]) + 1)
        employees.set_access(first["id"], (ADMIN,))  # no longer a broker, but the ID stays theirs
        second = self.add(email="second@example.com")
        self.assertEqual(int(second["broker_id"][4:]), int(first["broker_id"][4:]) + 1)
        employees.set_access(first["id"], (BROKER,))
        self.assertEqual(next(p for p in employees.directory() if p["id"] == first["id"])["broker_id"], first["broker_id"])

    def test_a_new_analyst_can_sign_in_with_their_brokers_id(self):
        person = self.add(roles=(ANALYST,), works_for=self.id("Avery"))
        self.assertIsNone(person["broker_id"])
        self.assertEqual(employees.sign_in(ANALYST, person["email"], "BRK-1001")["owner_id"], self.id("Avery"))

    def test_someone_with_both_roles_can_work_for_themselves(self):
        person = self.add(roles=(BROKER, ANALYST), own_analyst=True)
        self.assertEqual(person["works_for_broker_id"], person["id"])
        self.assertEqual(employees.sign_in(ANALYST, person["email"], person["broker_id"])["roles"], [BROKER, ANALYST])

    def test_bad_details_are_refused_and_nothing_is_saved(self):
        before = len(employees.directory())
        for name, changes in {"no name": {"name": "  "}, "bad email": {"email": "nope"}, "no office": {"office": None},
                              "email in use": {"email": "Demo.Broker@example.com"}, "no role": {"roles": ()},
                              "administrator and broker": {"roles": (ADMIN, BROKER)},
                              "analyst without a broker": {"roles": (ANALYST,)},
                              "analyst for an analyst": {"roles": (ANALYST,), "works_for": self.id("Riley")},
                              "analyst for a disabled broker": {"roles": (ANALYST,), "works_for": self.id("Anselm")},
                              "analyst for themselves": {"roles": (ANALYST,), "own_analyst": True}}.items():
            with self.subTest(name), self.assertRaises(ValueError):
                self.add(**changes)
        self.assertEqual(len(employees.directory()), before)

    def test_reassigning_an_analyst_changes_what_they_can_sign_in_to(self):
        changes = employees.set_access(self.id("Riley"), (ANALYST,), self.id("Jules"))
        self.assertEqual(changes, ["Works for: Avery Sample → Jules Dual (SAMPLE)"])
        self.assertEqual(self.refused(ANALYST, "riley.analyst@example.com", "BRK-1001"), employees.PAIR_ERROR)
        self.assertEqual(employees.sign_in(ANALYST, "riley.analyst@example.com", "BRK-1002")["owner_id"], self.id("Jules"))

    def test_a_broker_with_analysts_or_deals_has_to_stay_a_broker(self):
        with self.assertRaisesRegex(ValueError, "Riley Analyst"):
            employees.set_access(self.id("Avery"), (ADMIN,))
        employees.set_access(self.id("Riley"), (ANALYST,), self.id("Jules"))
        with self.assertRaisesRegex(ValueError, "Deals still belong"):
            employees.set_access(self.id("Avery"), (ADMIN,))

    def test_every_change_is_logged_with_who_and_when(self):
        with self.acting_as("Morgan", ADMIN):
            new = self.add(roles=(ANALYST,), works_for=self.id("Avery"), by="Someone else")
            employees.set_access(new["id"], (BROKER, ANALYST), new["id"])
            employees.set_status(new["id"], "Disabled")
            self.assertFalse(employees.set_status(new["id"], "Disabled"))  # nothing changed: not logged again
            employees.set_status(new["id"], "Active")
            rows = employees.log_rows(new["id"])
        self.assertEqual([r["action"] for r in reversed(rows)],
                         ["Account created", "Role changed", "Analyst reassigned", "Account disabled", "Account re-enabled"])
        self.assertEqual({(r["actor_id"], r["actor_name"]) for r in rows}, {(self.id("Morgan"), "Morgan Admin (SAMPLE)")})
        self.assertTrue(all(r["created_at"] for r in rows))
        self.assertEqual(new["created_by"], "Morgan Admin (SAMPLE)")
        self.assertEqual(rows[3]["detail"], "Analyst → Broker and Analyst")

    def test_an_administrator_cannot_change_their_own_account(self):
        with self.acting_as("Morgan", ADMIN):
            for change in (lambda: employees.set_status(self.id("Morgan"), "Disabled"),
                           lambda: employees.set_access(self.id("Morgan"), (BROKER,))):
                with self.assertRaisesRegex(ValueError, "your own account"):
                    change()
        self.assertEqual(self.person("Morgan")["status"], "Active")

    def test_search_and_filters(self):
        everyone = employees.directory()

        def names(**filters):
            return {p["name"].split()[0] for p in employees.filter_people(everyone, **filters)}
        self.assertEqual(names(search="riley"), {"Riley"})
        self.assertEqual(names(search="BRK-1001"), {"Avery", "Riley"})  # the broker and the analyst who works for them
        self.assertEqual(names(search="fort sample", role=ANALYST, office="Fort Worth"), {"Riley", "Marisol"})
        self.assertEqual(names(status="Disabled"), {"Hollis", "Anselm"})
        self.assertEqual(names(role=ADMIN), {"Morgan", "Teagan", "Desmond"})
        self.assertEqual(names(search="no such person"), set())


class TestRoleChecks(EmployeeCase):
    """Every function that writes or uses the AI is checked, whatever the screen shows."""

    ANALYST_ONLY = [
        corrections.apply, corrections.undo, corrections.confirm_flag, corrections.approve, corrections.reopen,
        documents.add_documents, documents.set_type, documents.mark_reference, documents.unlock, documents.read_now,
        drafting.generate_draft, drafting.save_edit, drafting.flag_for_producer, drafting.approve, research.set_status,
        research.run_research, new_deal.draft_from_description, new_deal.create_from_draft, new_deal.create_from_uploads,
        transcribe.transcribe, correction_ai.understand, pipeline.process_deal, qa.ask, qa.ask_all,
        connections.set_enabled, connections.run_research, connections.import_report]
    BOTH = [
        deals.quick_create, deals.create_deal, deals.update_details, deals.undo_changes, deals.set_photo, deals.add_note,
        om_slots.set_value, om_slots.approve, om_slots.unapprove, om_slots.set_assumption, om_slots.approve_assumption,
        om_slots.save_profile, om_assets.add_to_slot, om_assets.use_on_slot, om_assets.take_off_slot,
        om_assets.sort_photos, om_assets.apply_plan, om_interview.apply, om_interview.read_reply,
        om_interview.friendlier, om_drafting.draft_all_text, om_drafting.propose_assumptions, om_export.export,
        om_autopilot.start, recommendations.generate_ai, recommendations.set_rule_status, recommendations.set_ai_status,
        briefs.generate_brief, notifications.add_meeting, notifications.add_email_to_deal, notifications.mark_read]
    BROKER_ONLY = [memos.create, memos.update, memos.delete, memos.find, memos.tidy]
    ADMIN_ONLY = [employees.add, employees.set_access, employees.set_status, employees.directory, employees.log_rows]

    def test_the_wrong_role_is_refused_before_anything_runs(self):
        people = {ADMIN: "Morgan", BROKER: "Avery", ANALYST: "Riley"}
        for functions, roles in ((self.ANALYST_ONLY, (ANALYST,)), (self.BOTH, (BROKER, ANALYST)),
                                 (self.BROKER_ONLY, (BROKER,)), (self.ADMIN_ONLY, (ADMIN,))):
            for function in functions:
                self.assertEqual(set(function.allowed_roles), set(roles), function.__qualname__)
                for role in set(permissions.ROLES) - set(roles):
                    with self.subTest(f"{function.__module__}.{function.__name__} as {role}"), \
                            self.acting_as(people[role], role), self.assertRaisesRegex(permissions.Denied, "available to"):
                        function()  # refused on the role alone, so the arguments do not matter

    def test_signed_out_or_disabled_means_no_access(self):
        with mock.patch.object(permissions, "current", lambda: permissions.NOBODY):
            with self.assertRaisesRegex(permissions.Denied, "not signed in"):
                deals.quick_create("Anything")
            from app import queries
            self.assertEqual((queries.list_deals(), queries.deal_choices(), queries.meetings()), ([], [], []))
        with self.acting_as("Riley", ANALYST):
            employees_status = db.get_connection()
            with employees_status:
                employees_status.execute("UPDATE employees SET status = 'Disabled' WHERE id = ?", (self.id("Riley"),))
            employees_status.close()
            with self.assertRaises(permissions.Denied):  # at once, not at their next sign-in
                qa.ask(self.deals["fallowmere"], "Anything")

    def test_another_brokers_deal_cannot_be_read_or_changed(self):
        from app import queries
        other = self.deal_of("Jules")
        for name, role in (("Avery", BROKER), ("Riley", ANALYST)):
            with self.subTest(role), self.acting_as(name, role):
                self.assertEqual({d["id"] for d in queries.list_deals()}, set(self.deals.values()))
                self.assertEqual({d["id"] for d in queries.projects()}, set(self.deals.values()))
                self.assertEqual(len(queries.feed_rows()["om"]), 3)
                self.assertNotIn("Leasing catch-up", [m["title"] for m in queries.meetings()])
                self.assertIsNone(queries.get_deal(other))
                self.assertIsNone(deals.check_name("Larkmoor Office Court (SAMPLE - fictional)")[1])  # no hint it exists
                for read in (queries.deal_units, queries.om_facts, queries.deal_documents, queries.deal_notes):
                    with self.assertRaises(permissions.Denied):
                        read(other)
                for write in (lambda: deals.update_details(other, {"name": "Taken"}, "x"),
                              lambda: deals.add_note(other, "Hello", "Typed"),
                              lambda: om_slots.set_value(other, "property.address", "1 Test St", "x")):
                    with self.assertRaisesRegex(permissions.Denied, "could not be found"):
                        write()

    def test_things_inside_another_brokers_deal_are_protected_too(self):
        other = self.deal_of("Jules")
        conn = db.get_connection()
        with conn:
            document = conn.execute("SELECT id FROM documents WHERE deal_id = ?", (other,)).fetchone()["id"]
            draft = conn.execute("INSERT INTO drafts (deal_id, text) VALUES (?, 'Draft')", (other,)).lastrowid
            meeting = conn.execute("SELECT id FROM meetings WHERE deal_id = ?", (other,)).fetchone()["id"]
        conn.close()
        with self.acting_as("Riley", ANALYST):
            for write in (lambda: documents.mark_reference(document), lambda: drafting.approve(draft),
                          lambda: drafting.save_edit(draft, "Changed"), lambda: documents.mark_reference(99999),
                          lambda: briefs.generate_brief(meeting),
                          lambda: connections.run_research({"id": other, "property_type": "Office", "submarket": "X"})):
                with self.assertRaisesRegex(permissions.Denied, "could not be found"):
                    write()

    def test_all_deals_chat_answers_only_from_the_brokers_deals(self):
        prompts = []
        with self.acting_as("Riley", ANALYST), mock.patch.object(qa, "_generate") as generate, \
                mock.patch.object(qa, "label_all_reply"), mock.patch.object(qa.gemini, "get_client"):
            qa.ask_all("Which deals do I have?")
            prompts.append(generate.call_args.args[1])
        self.assertIn("Number of deals: 3", prompts[0])
        self.assertNotIn("Larkmoor", prompts[0])

    def test_new_deals_and_meetings_belong_to_the_broker(self):
        from datetime import datetime
        with self.acting_as("Riley", ANALYST):
            deal, _ = deals.quick_create("Made By The Analyst")
            notifications.add_meeting("Made by the analyst", datetime(2026, 1, 1, 10))
        with self.acting_as("Avery", BROKER):
            from app import queries
            self.assertEqual(queries.get_deal(deal)["owner_id"], self.id("Avery"))
            self.assertIn("Made by the analyst", [m["title"] for m in queries.meetings()])

    def test_read_and_dismissed_items_are_each_persons_own(self):
        from datetime import datetime
        from app import queries
        with self.acting_as("Riley", ANALYST):
            notifications.dismiss("email:1", datetime(2026, 1, 1))
            self.assertIn("email:1", queries.feed_rows()["state"])
        with self.acting_as("Avery", BROKER):
            self.assertNotIn("email:1", queries.feed_rows()["state"])

    def test_the_om_contact_is_the_deals_broker_and_others_cannot_change_them(self):
        from app import queries
        with self.acting_as("Riley", ANALYST):
            facts = queries.om_facts(self.deals["fallowmere"], "riley.analyst@example.com")
            self.assertEqual(facts["profile"]["full_name"], "Avery Sample")
            om_slots.save_profile("demo.broker@example.com", "EVP (sample)", "(555) 010-0143")
            with self.assertRaises(permissions.Denied):
                om_slots.save_profile("jules.dual@example.com", "Changed", "")
            self.assertEqual(queries.profile()["title"], "EVP (sample)")


if __name__ == "__main__":
    unittest.main()
