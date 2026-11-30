"""Memos, connected apps and the tidy-up: a broker's own, checked in code. Gemini is always simulated."""

import json
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from app import queries
from services import broker_apps, feed, gemini, memos, permissions
from services.permissions import ANALYST, BROKER
from tests.test_employees import EmployeeCase


class TestMemos(EmployeeCase):
    def setUp(self):
        super().setUp()
        patcher = self.acting_as("Avery", BROKER)
        patcher.start()
        self.addCleanup(mock.patch.stopall)
        self.meeting = next(m["id"] for m in queries.meetings() if m["title"] == "Client call")

    def create(self, **changes):
        return memos.create(**{"kind": "Daily", "memo_date": "2026-11-30", "title": "Monday notes",
                               "body": "- Called Dana\n- **Roof** quote due", **changes})

    def test_create_edit_search_and_delete(self):
        daily = self.create()
        about = self.create(kind="Meeting", title="Pricing call", body="- Send nothing yet", memo_date="2026-11-29",
                            meeting_id=self.meeting, deal_id=self.deals["fallowmere"])
        self.assertEqual([m["id"] for m in memos.find()], [daily, about])  # newest date first
        self.assertEqual((memos.find()[1]["meeting_title"], memos.find()[1]["deal_id"]),
                         ("Client call", self.deals["fallowmere"]))
        for search, expected in (("roof", [daily]), ("FALLOWMERE pricing", [about]), ("dana reyes", [about]),
                                 ("100%", []), ("", [daily, about])):
            with self.subTest(search):
                self.assertEqual([m["id"] for m in memos.find(search)], expected)
        memos.update(daily, "Daily", "2026-11-30", "Changed title", "- New text")
        self.assertEqual((memos.find("changed")[0]["body"], memos.find("changed")[0]["kind"]), ("- New text", "Daily"))
        memos.delete(daily)
        self.assertEqual([m["id"] for m in memos.find()], [about])
        with self.assertRaisesRegex(ValueError, "could not be found"):
            memos.delete(daily)

    def test_bad_memos_are_refused(self):
        with mock.patch.object(permissions, "current", return_value=None):
            others_deal = self.deal_of("Jules")
        for name, changes in {"no title": {"title": " "}, "no text": {"body": "\n"}, "bad kind": {"kind": "Weekly"},
                              "bad date": {"memo_date": "soon"}, "meeting memo without a meeting": {"kind": "Meeting"},
                              "someone else's deal": {"deal_id": others_deal}, "unknown meeting": {"kind": "Meeting", "meeting_id": 999},
                              "too long": {"body": "x" * (memos.BODY_MAX + 1)}}.items():
            with self.subTest(name), self.assertRaises(ValueError):
                self.create(**changes)
        self.assertEqual(memos.find(), [])

    def test_only_the_writer_can_see_change_or_delete_a_memo(self):
        memo = self.create()
        with self.acting_as("Jules", BROKER):
            self.assertEqual(memos.find(), [])
            self.assertEqual(memos.find(employee_id=self.id("Avery")), [])  # asking for someone else's changes nothing
            for change in (lambda: memos.update(memo, "Daily", "2026-11-30", "Taken", "x"), lambda: memos.delete(memo)):
                with self.assertRaisesRegex(ValueError, "could not be found"):
                    change()
        with self.acting_as("Riley", ANALYST), self.assertRaisesRegex(permissions.Denied, "available to brokers"):
            memos.find()
        self.assertEqual(memos.find()[0]["title"], "Monday notes")

    def test_saving_and_searching_never_call_gemini(self):
        with mock.patch.object(gemini, "get_client", side_effect=AssertionError("must not be called")):
            memo = self.create()
            memos.update(memo, "Daily", "2026-11-30", "Changed", "x")
            memos.find("x")
            memos.delete(memo)


class TestTidy(EmployeeCase):
    NOTES = "dana wants 2,400 SF by march 3... send her nothing yet, check roof quote"

    def tidy(self, reply, notes=NOTES):
        self.prompts = []

        def generate_content(**kwargs):
            self.prompts.append(kwargs["contents"])
            return SimpleNamespace(text=reply if isinstance(reply, str) else json.dumps(reply), usage_metadata=None)
        client = SimpleNamespace(models=SimpleNamespace(generate_content=generate_content))
        return memos.tidy(notes, client=client)

    def test_one_request_makes_bullets_and_action_items_and_saves_nothing(self):
        result = self.tidy({"bullets": ["Dana wants 2,400 SF by March 3"], "actions": ["- Check the roof quote"]})
        self.assertEqual(result, {"text": "- Dana wants 2,400 SF by March 3\n\n**Action items**\n\n- Check the roof quote",
                                  "removed": 0})
        self.assertEqual(len(self.prompts), 1)
        self.assertIn(self.NOTES, self.prompts[0])
        self.assertNotIn("Fallowmere", self.prompts[0])  # only the notes are sent
        self.assertEqual(memos.find(employee_id=self.id("Avery")), [])

    def test_a_line_with_a_number_that_is_not_in_the_notes_is_left_out(self):
        result = self.tidy({"bullets": ["Dana wants 2,400 SF", "Rent is $9.25"], "actions": ["Call on March 4"]})
        self.assertEqual(result, {"text": "- Dana wants 2,400 SF", "removed": 2})

    def test_an_unusable_reply_or_empty_notes_is_an_error(self):
        for reply in ("not json", {"bullets": []}, {"bullets": [], "actions": []}, {"bullets": ["Rent is $9"], "actions": []}):
            with self.subTest(reply), self.assertRaises(gemini.GeminiError):
                self.tidy(reply)
        with self.assertRaisesRegex(ValueError, "Write some notes"):
            self.tidy({"bullets": ["x"], "actions": []}, notes="  ")
        self.assertEqual(self.prompts, [])


class TestBrokerFeedAndApps(EmployeeCase):
    NOW = datetime(2026, 11, 30, 14, 0)

    def test_a_broker_sees_flags_meetings_oms_and_messages_but_not_the_analysts_queue(self):
        with self.acting_as("Avery", BROKER):
            items = queries.feed_items(self.NOW)[1]
        prefixes = {item.key.split(":")[0] for item in items}
        self.assertTrue({"flag", "meeting", "om", "email", "message"} <= prefixes, prefixes)
        self.assertFalse({"review", "doc", "draft", "research"} & prefixes)
        flag = next(item for item in items if item.kind == feed.FLAG)
        self.assertEqual((flag.actions, flag.can_hide), ((("See recommendation", "open_recommendations"),), False))
        self.assertIn(("Write memo", "write_memo"), next(i for i in items if i.kind == feed.MEETING).actions)

    def test_an_analyst_keeps_the_whole_feed_without_the_brokers_app_messages(self):
        with self.acting_as("Riley", ANALYST):
            prefixes = {item.key.split(":")[0] for item in queries.feed_items(self.NOW)[1]}
        self.assertTrue({"flag", "review", "doc", "om", "meeting", "email"} <= prefixes)
        self.assertNotIn("message", prefixes)

    def test_connecting_an_app_shows_its_simulated_message_for_that_broker_only(self):
        with self.acting_as("Avery", BROKER):
            self.assertEqual(set(broker_apps.connected()), {"demo_linkedin"})
            broker_apps.set_connected("demo_costar", True)
            broker_apps.set_connected("demo_costar", True)  # twice is harmless
            broker_apps.set_connected("demo_linkedin", False)
            messages = [i for i in queries.feed_items(self.NOW)[1] if i.kind == feed.MESSAGE]
            self.assertEqual([(m.message.split(":")[0], m.extra["simulated"]) for m in messages], [("CoStar", True)])
            with self.assertRaises(ValueError):
                broker_apps.set_connected("fred", True)
        with self.acting_as("Jules", BROKER):
            self.assertEqual(broker_apps.connected(), {})
        with self.acting_as("Riley", ANALYST), self.assertRaises(permissions.Denied):
            broker_apps.set_connected("demo_zillow", True)

    def test_every_app_is_a_demo_adapter_and_its_message_says_it_is_made_up(self):
        for app, provides in broker_apps.available():
            self.assertTrue(app.simulated and provides)
            self.assertTrue(broker_apps.APPS[app.id][1].startswith("Made-up"))
