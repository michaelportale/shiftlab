"""Scheduler and reconcile loop, with the phone mocked out.

Covers the four things that would actually bite: a window that crosses
midnight, a locked shift that must not end early, reconcile running every
minute forever without stacking profiles, and a phone that is not there.
"""
from __future__ import annotations

import os
import plistlib
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from shiftd import profiles
from shiftd.engine import Engine, EngineError, LockedShiftActive, schedule_remaining
from shiftd.state import StateStore
from shiftd.transport import Transport
from tests.support import FakeClock, FakeTransport, make_config

SOCIAL = profiles.identifier_for("social")
GAMES = profiles.identifier_for("games")

SLEEP_RULE = {
    "name": "sleep",
    "kind": "schedule",
    "blocklist": "social",
    "days": "daily",
    "start": "22:30",
    "end": "07:00",
    "locked": True,
}
WORKDAY_RULE = {
    "name": "workday",
    "kind": "schedule",
    "blocklist": "social",
    "days": ["mon", "tue", "wed", "thu", "fri"],
    "start": "09:00",
    "end": "12:30",
    "locked": False,
}
DEEP_WORK_RULE = {
    "name": "deep-work",
    "kind": "session",
    "blocklist": "social",
    "duration": "90m",
    "locked": False,
}


def local(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M")


class EngineTestCase(unittest.TestCase):
    def build(self, rules=None, installed=None, reachable=True, at="2026-09-15 12:00"):
        self.dir = Path(tempfile.mkdtemp(prefix="shiftd-engine-"))
        self.clock = FakeClock()
        self.clock.set_local(at)
        self.config = make_config(rules if rules is not None else [SLEEP_RULE])
        self.store = StateStore(self.dir / "state.json", clock=self.clock)
        self.store.load()
        self.transport = FakeTransport(reachable=reachable, installed=installed)
        self.engine = Engine(
            self.config,
            self.store,
            self.transport,
            clock=self.clock,
            profile_dir=self.dir / "profiles",
        )
        return self.engine


# ---------------------------------------------------------------------------
# schedule maths
# ---------------------------------------------------------------------------

class TestScheduleWindows(EngineTestCase):
    def setUp(self):
        self.build()
        self.sleep = self.config.rule("sleep")
        self.workday = make_config([WORKDAY_RULE]).rule("workday")

    def test_inactive_one_minute_before_start(self):
        self.assertIsNone(schedule_remaining(self.sleep, local("2026-09-15 22:29")))

    def test_active_exactly_at_start(self):
        remaining = schedule_remaining(self.sleep, local("2026-09-15 22:30"))
        self.assertEqual(remaining, 8.5 * 3600)

    def test_active_after_midnight_belongs_to_the_previous_day(self):
        remaining = schedule_remaining(self.sleep, local("2026-09-16 02:00"))
        self.assertEqual(remaining, 5 * 3600)

    def test_last_minute_of_the_window_is_still_active(self):
        self.assertEqual(schedule_remaining(self.sleep, local("2026-09-16 06:59")), 60)

    def test_inactive_exactly_at_end(self):
        self.assertIsNone(schedule_remaining(self.sleep, local("2026-09-16 07:00")))

    def test_crossing_midnight_uses_the_starting_day_for_day_matching(self):
        friday_only = make_config(
            [dict(SLEEP_RULE, name="fri-night", days=["fri"])]
        ).rule("fri-night")
        # Friday 23:00, inside the window that started Friday.
        self.assertIsNotNone(schedule_remaining(friday_only, local("2026-09-18 23:00")))
        # Saturday 02:00, still the Friday window.
        self.assertIsNotNone(schedule_remaining(friday_only, local("2026-09-19 02:00")))
        # Saturday 23:00 is a Saturday window, which this rule does not have.
        self.assertIsNone(schedule_remaining(friday_only, local("2026-09-19 23:00")))
        # Sunday 02:00 would be the Saturday window. Also not this rule.
        self.assertIsNone(schedule_remaining(friday_only, local("2026-09-20 02:00")))

    def test_same_day_window_does_not_wrap(self):
        self.assertIsNotNone(schedule_remaining(self.workday, local("2026-09-15 09:00")))
        self.assertIsNone(schedule_remaining(self.workday, local("2026-09-15 12:30")))
        self.assertIsNone(schedule_remaining(self.workday, local("2026-09-15 20:00")))
        # Saturday is not a weekday.
        self.assertIsNone(schedule_remaining(self.workday, local("2026-09-19 10:00")))

    def test_disabled_rule_never_matches(self):
        off = make_config([dict(SLEEP_RULE, enabled=False)]).rule("sleep")
        self.assertIsNone(schedule_remaining(off, local("2026-09-15 23:00")))

    def test_locked_rule_wins_over_a_longer_unlocked_one(self):
        engine = self.build(
            rules=[
                dict(WORKDAY_RULE, name="long", blocklist="games", start="08:00", end="23:00"),
                dict(SLEEP_RULE, name="short-locked", start="09:00", end="10:00", blocklist="social"),
            ],
            at="2026-09-15 09:30",
        )
        active = engine.active_schedule()
        self.assertIsNotNone(active)
        self.assertEqual(active[0].name, "short-locked")


# ---------------------------------------------------------------------------
# reconcile
# ---------------------------------------------------------------------------

class TestReconcile(EngineTestCase):
    def test_no_window_means_nothing_installed(self):
        engine = self.build(at="2026-09-15 12:00")
        report = engine.reconcile()
        self.assertIsNone(report.target)
        self.assertEqual(self.transport.installs, [])
        self.assertIsNone(engine.store.current)

    def test_window_start_installs_the_profile(self):
        engine = self.build(at="2026-09-15 22:31")
        report = engine.reconcile()
        self.assertEqual(report.target.blocklist, "social")
        self.assertTrue(report.target.locked)
        self.assertEqual(self.transport.installs, [SOCIAL])
        self.assertTrue(engine.store.current.applied)
        self.assertTrue(engine.store.current.locked)

    def test_reconcile_is_idempotent(self):
        engine = self.build(at="2026-09-15 22:31")
        engine.reconcile()
        for _ in range(5):
            self.clock.advance(60)
            report = engine.reconcile()
        self.assertEqual(self.transport.count_installs(SOCIAL), 1)
        self.assertEqual(self.transport.removals, [])
        self.assertFalse(report.changed)

    def test_profile_deleted_behind_our_back_is_reasserted(self):
        engine = self.build(at="2026-09-15 22:31")
        engine.reconcile()
        self.transport.drop_profile(SOCIAL)
        self.clock.advance(60)
        report = engine.reconcile()
        self.assertEqual(self.transport.count_installs(SOCIAL), 2)
        self.assertTrue(report.changed)

    def test_stale_profile_from_another_blocklist_is_removed(self):
        engine = self.build(at="2026-09-15 22:31", installed={GAMES})
        engine.reconcile()
        self.assertIn(GAMES, self.transport.removals)
        self.assertEqual(self.transport.installs, [SOCIAL])

    def test_window_end_removes_the_profile(self):
        engine = self.build(at="2026-09-15 22:31")
        engine.reconcile()
        self.clock.advance(8.5 * 3600)  # past 07:00
        report = engine.reconcile()
        self.assertIsNone(report.target)
        self.assertIsNone(engine.store.current)
        self.assertEqual(self.transport.removals, [SOCIAL])
        self.assertNotIn(SOCIAL, self.transport.installed)

    def test_content_change_reinstalls_once(self):
        engine = self.build(at="2026-09-15 22:31")
        engine.reconcile()
        bigger = make_config([SLEEP_RULE])
        bigger.blocklists["social"] = ("com.burbn.instagram", "com.reddit.Reddit", "tv.twitch")
        engine.config = bigger
        self.clock.advance(60)
        engine.reconcile()
        self.assertEqual(self.transport.count_installs(SOCIAL), 2)
        self.clock.advance(60)
        engine.reconcile()
        self.assertEqual(self.transport.count_installs(SOCIAL), 2)


class TestUnreachableDevice(EngineTestCase):
    def test_unreachable_phone_does_not_raise_and_keeps_the_shift(self):
        engine = self.build(at="2026-09-15 22:31", reachable=False)
        report = engine.reconcile()
        self.assertTrue(report.ok)
        self.assertFalse(report.device_reachable)
        self.assertIsNotNone(engine.store.current)
        self.assertFalse(engine.store.current.applied)
        self.assertGreaterEqual(engine.store.current.apply_attempts, 1)

    def test_profile_is_asserted_when_the_phone_comes_back(self):
        engine = self.build(at="2026-09-15 22:31", reachable=False)
        for _ in range(3):
            engine.reconcile()
            self.clock.advance(60)
        self.assertEqual(self.transport.installs, [])

        self.transport.reachable_flag = True
        report = engine.reconcile()
        self.assertEqual(self.transport.installs, [SOCIAL])
        self.assertTrue(engine.store.current.applied)
        self.assertTrue(report.device_reachable)

    def test_time_served_still_counts_while_unreachable(self):
        engine = self.build(at="2026-09-15 22:31", reachable=False)
        engine.reconcile()
        remaining_at_start = engine.store.current.remaining_s
        self.clock.advance(3600)
        engine.reconcile()
        self.assertAlmostEqual(engine.store.current.remaining_s, remaining_at_start - 3600, places=3)

    def test_a_real_failure_is_reported_not_swallowed(self):
        engine = self.build(at="2026-09-15 22:31")
        self.transport.fail_install = "MCInstallationErrorDomain 4001"
        report = engine.reconcile()
        self.assertFalse(report.ok)
        self.assertTrue(any("4001" in error for error in report.errors))


class TestLockedShift(EngineTestCase):
    def test_unshift_is_refused_while_locked(self):
        engine = self.build(at="2026-09-15 22:31")
        engine.reconcile()
        with self.assertRaises(LockedShiftActive) as caught:
            engine.unshift()
        self.assertIn("locked", str(caught.exception))
        self.assertIsNotNone(engine.store.current)
        self.assertIn(SOCIAL, self.transport.installed)

    def test_starting_another_shift_is_refused_while_locked(self):
        engine = self.build(at="2026-09-15 22:31")
        engine.reconcile()
        with self.assertRaises(LockedShiftActive):
            engine.start("games", duration_s=600)

    def test_clock_jump_past_the_window_does_not_end_a_locked_shift(self):
        engine = self.build(at="2026-09-15 22:31")
        engine.reconcile()
        self.clock.advance(60)
        engine.reconcile()

        # `sudo date 0900` at 23:32.
        self.clock.jump_wall(10 * 3600)
        report = engine.reconcile()

        self.assertTrue(report.clock_jumped)
        self.assertIsNotNone(engine.store.current)
        self.assertTrue(engine.store.current.locked)
        self.assertEqual(report.target.blocklist, "social")
        self.assertIn(SOCIAL, self.transport.installed)
        self.assertEqual(self.transport.removals, [])

    def test_locked_shift_ends_when_the_budget_is_actually_served(self):
        engine = self.build(at="2026-09-15 22:31")
        engine.reconcile()
        self.clock.advance(8.5 * 3600)
        engine.reconcile()
        self.assertIsNone(engine.store.current)
        self.assertNotIn(SOCIAL, self.transport.installed)

    def test_locked_shift_survives_a_daemon_restart(self):
        engine = self.build(at="2026-09-15 22:31")
        engine.reconcile()

        restarted_store = StateStore(self.store.path, clock=self.clock)
        restarted_store.load()
        restarted = Engine(
            self.config, restarted_store, self.transport, clock=self.clock,
            profile_dir=self.dir / "profiles",
        )
        with self.assertRaises(LockedShiftActive):
            restarted.unshift()

    def test_deleting_the_rule_from_config_does_not_release_a_locked_shift(self):
        engine = self.build(at="2026-09-15 22:31")
        engine.reconcile()
        engine.config = make_config([])  # rule gone
        self.clock.advance(60)
        report = engine.reconcile()
        self.assertEqual(report.target.blocklist, "social")
        self.assertIsNotNone(engine.store.current)

    def test_locked_window_takes_over_from_an_unlocked_shift(self):
        engine = self.build(at="2026-09-15 22:29")
        engine.start("games")
        engine.reconcile()
        self.clock.advance(60)
        engine.reconcile()
        self.assertIsNotNone(engine.store.locked_hold())
        self.assertEqual(self.transport.installed, {SOCIAL})

    def test_unlocked_window_does_not_take_over(self):
        engine = self.build(rules=[WORKDAY_RULE], at="2026-09-15 08:59")
        engine.start("games", duration_s=3600)
        self.clock.advance(120)
        self.assertEqual(engine.reconcile().target.blocklist, "games")

    def test_takeover_is_recorded_even_when_the_phone_is_away(self):
        engine = self.build(at="2026-09-15 22:29")
        engine.start("games")
        self.transport.reachable_flag = False
        self.clock.advance(60)
        engine.reconcile()
        self.assertEqual(engine.store.locked_hold().rule, "sleep")

    def apps_on_phone(self):
        doc = plistlib.loads(self.transport.contents[SOCIAL])
        return doc["PayloadContent"][0]["blockedAppBundleIDs"]

    def test_config_edits_can_add_apps_to_a_locked_shift_but_not_remove_them(self):
        engine = self.build(at="2026-09-15 22:31")
        engine.reconcile()
        engine.config = make_config([SLEEP_RULE], blocklists={"social": ["tv.twitch"]})
        engine.reconcile()
        self.assertEqual(
            self.apps_on_phone(), ["com.burbn.instagram", "com.reddit.Reddit", "tv.twitch"]
        )

    def test_deleting_the_blocklist_does_not_release_a_locked_shift(self):
        engine = self.build(at="2026-09-15 22:31")
        engine.reconcile()
        engine.config = make_config([])
        del engine.config.blocklists["social"]
        self.transport.drop_profile(SOCIAL)
        report = engine.reconcile()
        self.assertTrue(report.ok, report.errors)
        self.assertEqual(self.apps_on_phone(), ["com.burbn.instagram", "com.reddit.Reddit"])

    def lock_then_edit(self, before, after, reachable=True):
        """Start the locked sleep shift, edit [daemon], and return the profile on the phone."""
        engine = self.build(at="2026-09-15 22:31", reachable=reachable)
        engine.config = make_config([SLEEP_RULE], daemon=before)
        engine.reconcile()
        self.store.load()  # the edit is seen by a later process
        self.transport.reachable_flag = True
        engine.config = make_config([SLEEP_RULE], daemon=after)
        self.assertTrue(engine.reconcile().ok)
        doc = plistlib.loads(self.transport.contents[SOCIAL])
        passwords = [p["RemovalPassword"] for p in doc["PayloadContent"] if "RemovalPassword" in p]
        return doc["PayloadRemovalDisallowed"], passwords

    def test_config_edits_cannot_make_a_locked_profile_removable(self):
        weaker = {"profile_removal_disallowed": False, "removal_password": "known"}
        self.assertEqual(self.lock_then_edit({}, weaker), (True, []))

    def test_removal_settings_are_fixed_even_if_the_phone_was_away_at_the_start(self):
        weaker = {"profile_removal_disallowed": False, "removal_password": "known"}
        self.assertEqual(self.lock_then_edit({}, weaker, reachable=False), (True, []))

    def test_removal_password_set_before_the_lock_keeps_working(self):
        kept = {"removal_password": "sealed"}
        self.assertEqual(self.lock_then_edit(kept, kept), (True, ["sealed"]))

    def test_swapping_the_removal_password_during_a_lock_does_not_install_the_new_one(self):
        self.assertEqual(
            self.lock_then_edit({"removal_password": "sealed"}, {"removal_password": "known"}),
            (True, []),
        )

    def test_config_edits_can_make_a_locked_profile_harder_to_remove(self):
        self.assertEqual(
            self.lock_then_edit({"profile_removal_disallowed": False}, {}), (True, [])
        )

    def test_unshift_succeeds_once_a_locked_shift_budget_has_elapsed(self):
        engine = self.build(rules=[], at="2026-09-15 12:00")
        engine.start("social", duration_s=600, locked=True)
        engine.reconcile()
        self.clock.advance(600)
        ended = engine.unshift()
        self.assertIsNotNone(ended)
        self.assertIsNone(engine.store.current)


class TestManualShifts(EngineTestCase):
    def test_shift_by_blocklist_name(self):
        engine = self.build(rules=[], at="2026-09-15 12:00")
        engine.start("social", duration_s=90 * 60)
        report = engine.reconcile()
        self.assertEqual(report.target.rule, "ad-hoc")
        self.assertEqual(self.transport.installs, [SOCIAL])

    def test_shift_by_rule_name_uses_the_rule_defaults(self):
        engine = self.build(rules=[DEEP_WORK_RULE], at="2026-09-15 12:00")
        shift = engine.start("deep-work")
        self.assertEqual(shift.remaining_s, 90 * 60)
        self.assertFalse(shift.locked)

    def test_unlocked_shift_can_be_ended_early(self):
        engine = self.build(rules=[], at="2026-09-15 12:00")
        engine.start("social", duration_s=3600)
        engine.reconcile()
        engine.unshift()
        report = engine.reconcile()
        self.assertIsNone(report.target)
        self.assertEqual(self.transport.removals, [SOCIAL])

    def test_unknown_name_is_a_clear_error(self):
        engine = self.build(rules=[], at="2026-09-15 12:00")
        with self.assertRaises(EngineError) as caught:
            engine.start("nope")
        self.assertIn("nope", str(caught.exception))

    def test_open_ended_locked_shift_is_refused(self):
        engine = self.build(rules=[], at="2026-09-15 12:00")
        with self.assertRaises(EngineError):
            engine.start("social", duration_s=None, locked=True)

    def test_manual_shift_outlives_a_schedule_window_it_overlaps(self):
        engine = self.build(rules=[WORKDAY_RULE], at="2026-09-15 12:00")
        engine.start("games", duration_s=2 * 3600)
        report = engine.reconcile()
        self.assertEqual(report.target.blocklist, "games")
        self.clock.advance(1800)  # 12:30, workday window over anyway
        report = engine.reconcile()
        self.assertEqual(report.target.blocklist, "games")

    def test_time_before_the_shift_started_is_not_charged_to_it(self):
        engine = self.build(rules=[], at="2026-09-15 12:00")
        engine.reconcile()
        self.clock.advance(2 * 3600)
        engine.start("social", duration_s=90 * 60, locked=True)
        engine.reconcile()
        self.assertEqual(engine.store.current.remaining_s, 90 * 60)

    def test_unshift_skips_the_rest_of_an_unlocked_window_only(self):
        engine = self.build(rules=[WORKDAY_RULE], at="2026-09-15 10:00")
        engine.reconcile()
        engine.unshift()
        self.assertIsNone(engine.reconcile().target)
        reloaded = StateStore(self.store.path, clock=self.clock)  # launchd's next pass
        reloaded.load()
        engine.store = reloaded
        self.clock.advance(60)
        self.assertIsNone(engine.reconcile().target)
        self.clock.advance(24 * 3600)  # Wednesday 10:01
        self.assertEqual(engine.reconcile().target.rule, "workday")

    def test_skip_recorded_with_a_wrong_clock_does_not_outlive_its_window(self):
        engine = self.build(rules=[WORKDAY_RULE], at="2027-09-15 10:00")
        engine.reconcile()
        engine.unshift()
        engine.reconcile()
        self.clock.set_local("2026-09-16 10:00")  # clock corrected
        self.assertEqual(engine.reconcile().target.rule, "workday")

    def test_locked_window_cannot_be_skipped(self):
        engine = self.build(at="2026-09-15 22:31")
        engine.start("games", duration_s=3600)
        engine.unshift()
        self.assertEqual(engine.reconcile().target.rule, "sleep")

    def test_locking_a_skipped_rule_enforces_it_again(self):
        engine = self.build(rules=[WORKDAY_RULE], at="2026-09-15 10:00")
        engine.reconcile()
        engine.unshift()
        engine.config = make_config([dict(WORKDAY_RULE, locked=True)])
        self.assertEqual(engine.reconcile().target.rule, "workday")


class TestClockChanges(EngineTestCase):
    def setUp(self):
        self.addCleanup(time.tzset)
        patcher = mock.patch.dict(os.environ, {"TZ": "America/New_York"})
        patcher.start()
        self.addCleanup(patcher.stop)
        time.tzset()
        self.sleep = make_config([SLEEP_RULE]).rule("sleep")

    def test_window_is_an_hour_shorter_when_clocks_go_forward(self):
        self.assertEqual(schedule_remaining(self.sleep, local("2026-03-07 22:30")), 7.5 * 3600)

    def test_window_is_an_hour_longer_when_clocks_go_back(self):
        self.assertEqual(schedule_remaining(self.sleep, local("2026-10-31 22:30")), 9.5 * 3600)


class TestDryRun(EngineTestCase):
    def test_dry_run_touches_neither_the_phone_nor_the_state_file(self):
        self.build(at="2026-09-15 22:31")
        store = StateStore(self.dir / "dry-state.json", clock=self.clock, read_only=True)
        store.load()
        engine = Engine(
            self.config,
            store,
            Transport(udid="X", dry_run=True),
            clock=self.clock,
            profile_dir=self.dir / "profiles",
        )
        report = engine.reconcile(dry_run=True)
        self.assertEqual(report.target.blocklist, "social")
        self.assertFalse((self.dir / "dry-state.json").exists())
        self.assertIn("would do", report.render())

    def test_dry_run_does_not_write_profile_files(self):
        self.build(at="2026-09-15 22:31")
        store = StateStore(self.dir / "dry-state.json", clock=self.clock, read_only=True)
        store.load()
        engine = Engine(
            self.config,
            store,
            Transport(udid="X", dry_run=True),
            clock=self.clock,
            profile_dir=self.dir / "profiles",
        )
        engine.reconcile(dry_run=True)
        self.assertFalse((self.dir / "profiles").exists())


class TestWritesAreVerified(EngineTestCase):
    def test_install_that_exits_0_without_landing_is_an_error(self):
        engine = self.build(at="2026-09-15 22:31")
        self.transport.lies = True
        report = engine.reconcile()
        self.assertFalse(report.ok)
        self.assertFalse(engine.store.current.applied)

    def test_update_that_exits_0_without_landing_is_an_error_until_it_lands(self):
        engine = self.build(at="2026-09-15 22:31")
        engine.reconcile()
        engine.config = make_config([SLEEP_RULE], blocklists={"social": ["tv.twitch"]})
        self.transport.lies = True
        self.assertFalse(engine.reconcile().ok)
        self.assertFalse(engine.store.current.applied)
        self.transport.lies = False
        self.assertTrue(engine.reconcile().ok)
        self.assertIn(b"tv.twitch", self.transport.contents[SOCIAL])

    def test_removal_that_exits_0_without_removing_is_an_error(self):
        engine = self.build(at="2026-09-15 12:00", installed={SOCIAL})
        self.transport.lies = True
        self.assertFalse(engine.reconcile().ok)

    def test_phone_leaving_before_the_check_leaves_the_install_unconfirmed(self):
        engine = self.build(at="2026-09-15 22:31")
        install = self.transport.install_profile

        def install_then_leave(path):
            result = install(path)
            self.transport.reachable_flag = False
            return result

        self.transport.install_profile = install_then_leave
        report = engine.reconcile()
        self.assertTrue(report.ok, report.errors)
        self.assertFalse(engine.store.current.applied)


if __name__ == "__main__":
    unittest.main()
