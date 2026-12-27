import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "pissed/scripts"))
from control import connect, handle


def window(minutes, used, reset):
    return dict(windowDurationMins=minutes, usedPercent=used, resetsAt=reset)


def snapshot(short=20, week=40, s_end=8200, w_end=604000):
    return dict(
        ordinaryUsageAllowed=True,
        rateLimitsByLimitId={
            "codex": dict(
                limitId="codex",
                primary=window(300, short, s_end),
                secondary=window(10080, week, w_end),
            )
        },
    )


class Windows(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = connect(pathlib.Path(directory.name) / "quota.sqlite")
        self.addCleanup(self.db.close)

    def step(self, usage, time=1000, op="plan", **overrides):
        payload = dict(
            mode="fixed",
            targetMinutes="next",
            n=3,
            maxN=5,
            ready=9,
            qualityOK=True,
            usage=usage,
            at=time,
            until=700000,
        )
        payload.update(overrides)
        with self.db:
            return handle(self.db, op, "job", payload, time)

    def test_week_only_primary_and_fallback(self):
        data = dict(
            ordinaryUsageAllowed=True,
            rateLimits=dict(primary=window(10080, 14, 604000), secondary=None),
        )
        p = self.step(data, targetMinutes=None)
        self.assertEqual(
            (p["targetMinutes"], p["remaining"], p["workUntil"]), (10080, 86, 604000)
        )

    def test_disambiguate(self):
        p = self.step(snapshot(), targetMinutes=None)
        self.assertEqual(p["work"], "choose_window")
        self.assertEqual(p["availableMinutes"], [300, 10080])
        self.assertFalse(p["parallel"])
        self.assertEqual(
            self.step(snapshot(), targetMinutes=10080)["workUntil"], 604000
        )

    def test_slot_order_and_tighter_deadline(self):
        data = snapshot()
        bucket = data["rateLimitsByLimitId"]["codex"]
        bucket["primary"], bucket["secondary"] = bucket["secondary"], bucket["primary"]
        data["rateLimits"] = dict(primary=window(10080, 99, 3000))
        p = self.step(data, until=5200)
        self.assertEqual(
            (p["targetMinutes"], p["reset"], p["workUntil"]), (300, 8200, 5200)
        )
        self.assertEqual(p["parallel"], 3)

    def test_week_may_refresh_first(self):
        p = self.step(snapshot(w_end=2100))
        self.assertEqual((p["targetMinutes"], p["workSeconds"]), (10080, 1100))

    def test_week_guards_five_hours(self):
        p = self.step(snapshot(short=5, week=90))
        self.assertEqual((p["work"], p["reserveReachedMinutes"]), ("wrap", [10080]))
        self.assertNotIn("recheckAt", p)
        with self.assertRaises(ValueError):
            self.step(snapshot(short=5, week=90), op="claim", owner="one", item="a")

    def test_independent_reserves(self):
        p = self.step(snapshot(20, 65), reserves={"300": 5, "10080": 35})
        self.assertEqual((p["work"], p["limitingMinutes"]), ("wrap", 10080))
        with self.assertRaises(ValueError):
            self.step(snapshot(), reserves={"weekly": 1})

    def test_short_window_limited_long_run(self):
        p = self.step(snapshot(90, 10), targetMinutes=10080)
        self.assertEqual(
            (p["work"], p["recheckAt"], p["workUntil"]), ("wrap", 8200, 604000)
        )
        self.assertEqual(
            self.step(snapshot(90, 10), 8200, targetMinutes=10080)["work"],
            "refresh_sample",
        )
        p = self.step(snapshot(0, 11, s_end=26201), 8201, targetMinutes=10080)
        self.assertEqual((p["work"], p["workUntil"]), ("run", 604000))

    def test_no_rollover_extension(self):
        self.step(snapshot())
        self.assertEqual(self.step(snapshot(s_end=26200), 8200)["work"], "stop")
        self.assertEqual(self.step(snapshot(s_end=26200), 8300)["work"], "stop")

    def test_early_reset(self):
        self.step(snapshot())
        self.assertEqual(self.step(snapshot(0, 41, s_end=19300), 1300)["work"], "wrap")

    def test_fast_short_even_with_more_remaining(self):
        self.step(snapshot(10, 65))
        p = self.step(snapshot(20, 65), 1300)
        self.assertEqual((p["reason"], p["limitingMinutes"]), ("over_pace", 300))
        self.assertLess(p["parallel"], 3)

    def test_week_can_force_deceleration(self):
        self.step(snapshot(40, 60))
        p = self.step(snapshot(41, 64), 1300)
        self.assertEqual((p["limitingMinutes"], p["targetMinutes"]), (10080, 300))
        self.assertLess(p["parallel"], 3)

    def test_accelerate_when_both_under_pace(self):
        self.step(snapshot())
        p = self.step(snapshot(21, 40, s_end=8201, w_end=603999), 1300)
        self.assertEqual(p["parallel"], 5)
        self.assertEqual(p["workUntil"], 8200)

    def test_rollover_rebases_only_short_window(self):
        self.step(snapshot(20, 40, s_end=1200), mode="deadline", until=25000)
        p = self.step(snapshot(0, 41, s_end=19300), 1300, mode="deadline", until=25000)
        self.assertNotIn("pointsPerHour", p["windows"][0])
        self.assertEqual(p["windows"][1]["pointsPerHour"], 12)
        self.assertEqual(p["workUntil"], 25000)
        self.assertLessEqual(p["parallel"], 3)

    def test_absent_and_incomplete_data(self):
        self.step(snapshot())
        data = snapshot()
        data["rateLimitsByLimitId"]["codex"]["secondary"] = None
        for d in [
            data,
            None,
            snapshot(week=None),
            dict(snapshot(), ordinaryUsageAllowed=False),
            dict(snapshot(), ordinaryUsageAllowed=None),
        ]:
            self.assertEqual(self.step(d)["work"], "check_usage")
        changed = snapshot()
        changed["rateLimitsByLimitId"]["codex"]["spendControlReached"] = True
        self.assertEqual(self.step(changed)["parallel"], 0)
        self.assertEqual(
            self.step(snapshot(), time=1201, at=1000)["work"], "refresh_sample"
        )

    def test_invalid_target_and_conflict(self):
        self.assertEqual(self.step(snapshot(), targetMinutes=60)["work"], "check_usage")
        self.assertEqual(
            self.step(snapshot(), targetMinutes=300, reset=604000)["work"],
            "check_usage",
        )
        self.assertEqual(
            self.step(snapshot(), reset=8200, targetMinutes=None)["targetMinutes"], 300
        )

    def test_card_is_not_a_work_budget(self):
        card = dict(
            id="sample", account="example", expires=2100, free=True, status="available"
        )
        p = self.step(snapshot(10, 95), mode="card", card=card)
        self.assertEqual((p["work"], p["card"]), ("wrap", "scheduled"))
        self.assertEqual(
            self.step(snapshot(10, 95), 1600, mode="card", card=card)["card"],
            "manual_notice",
        )
