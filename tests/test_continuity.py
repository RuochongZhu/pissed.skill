from concurrent.futures import ThreadPoolExecutor
import pathlib
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch
from threading import Barrier

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "pissed/scripts"))
from control import connect, handle
from mac_desktop import probe


class Continuity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = pathlib.Path(tmp.name) / "jobs.sqlite"
        self.db = connect(self.file)
        self.addCleanup(self.db.close)
        power = patch("mac_desktop.probe", return_value=probe(lambda *args: ""))
        self.power = power.start()
        self.addCleanup(power.stop)
        self.data = dict(
            n=2,
            maxN=2,
            ready=1,
            mode="deadline",
            until=8000,
            period="week",
            used=20,
            allowed=True,
            qualityOK=True,
            item="paper",
            kind="research",
            owner="A",
            generation=1,
            desktop=False,
            authorized=True,
            accessible=True,
            proof="event-1",
            reason="window_blocked",
            reconciled=True,
            noInFlight=True,
            stopped=True,
            checkpoint="notes/1-4",
            remaining="read 5-7",
            to="B",
        )

    def do(self, op, now=1000, db=None, **values):
        db = db or self.db
        with db:
            db.execute("BEGIN IMMEDIATE")
            return handle(db, op, "run", dict(self.data, at=now, **values), now)

    def denied(self, op, **opts):
        self.assertRaises(ValueError, self.do, op, **opts)

    def running(self):
        for op in ("preflight", "claim", "dispatch", "begin"):
            self.do(op)

    def interrupted(self):
        self.running()
        self.do("release")
        self.do("preflight", owner="B")

    def test_resume_only_once_across_restart(self):
        self.interrupted()
        self.denied("guard")
        self.db.close()
        self.db = connect(self.file)
        self.addCleanup(self.db.close)
        new = self.do("handoff")
        self.assertEqual(
            (new["owner"], new["generation"], new["remaining"]), ("B", 2, "read 5-7")
        )
        self.denied("handoff")
        self.denied("record", state="verified")
        self.denied("guard")
        self.denied("begin")
        self.data.update(owner="B", generation=2)
        self.assertTrue(self.do("dispatch")["sendOnce"])
        self.denied("dispatch")
        self.do("record", state="sent")
        self.assertTrue(self.do("begin")["startOnce"])
        self.denied("begin")
        self.assertTrue(self.do("guard")["current"])
        self.do("record", state="verified")
        self.denied("release")
        self.denied("guard")
        status = self.do("status")
        self.assertEqual(len(status["items"]), 1)
        self.assertEqual(status["transfers"][0]["checkpoint"], "notes/1-4")
        self.assertEqual(status["assignments"][0]["state"], "verified")

    def test_healthy_and_silent_workers_stay_in_place(self):
        self.running()
        self.do("preflight", owner="B", now=1800)
        self.denied("handoff", now=1800)
        for reason in (
            "imbalance",
            "timeout",
            "shared_lock",
            "needs_permission",
            "approval",
            "busy",
        ):
            self.denied("release", reason=reason)
        self.assertTrue(self.do("guard", now=1801)["current"])
        self.assertTrue(self.do("record", state="sent")["received"])

    def test_release_needs_confirmed_stop(self):
        self.running()
        for key in (
            "stopped",
            "noInFlight",
            "reconciled",
            "proof",
            "checkpoint",
            "remaining",
            "generation",
            "owner",
        ):
            self.denied("release", **{key: None})
        self.do("record", state="parked")
        self.denied("release")

    def test_ambiguous_delivery_is_frozen(self):
        self.do("preflight")
        self.do("claim")
        self.do("dispatch")
        self.do("record", state="unknown")
        self.denied("dispatch")
        self.denied("begin")
        self.denied("release")
        self.denied("record", state="parked")
        self.denied("record", state="received")
        self.assertEqual(self.do("plan")["active"], 1)

    def test_external_never_transfers(self):
        self.data.update(kind="external")
        self.running()
        self.denied("release", kind="local")
        self.denied("handoff")

    def test_takeover_checks(self):
        self.interrupted()
        for opts in [
            dict(qualityOK=False),
            dict(to="A"),
            dict(to="C"),
            dict(now=1301),
            dict(used=99),
            dict(until=9000),
            dict(now=8001),
            dict(ready=0),
        ]:
            self.denied("handoff", **opts)
        self.do("preflight", item="other", owner="B")
        self.do("claim", item="other", owner="B")
        self.denied("handoff")
        self.do("preflight", owner="C")
        self.denied("handoff", to="C", n=1, maxN=1)
        self.do("stop")
        self.denied("handoff", to="C")

    def test_preflight_is_specific_and_fresh(self):
        self.denied("claim")
        self.do("preflight")
        self.denied("claim", now=1301)
        self.denied("claim", desktop=True)
        self.denied("claim", owner="B")
        self.do("claim")
        self.denied("dispatch", used=94)
        self.do("preflight", owner="B")
        self.do("release")
        self.denied("handoff")
        self.do("preflight", owner="B", authorized=False)
        self.denied("handoff")
        self.do("preflight", owner="B", accessible=False)
        self.denied("handoff")

    @patch("sys.platform", "darwin")
    def test_lock_blocks_gui_not_independent_work(self):
        self.power.return_value = probe(
            lambda *args: '"CGSSessionScreenIsLocked"=Yes' if args[-1] == "-d1" else ""
        )
        self.assertFalse(self.do("preflight", desktop=True)["readyNow"])
        self.denied("claim", desktop=True)
        result = self.do("preflight")
        self.assertTrue(result["readyNow"])
        self.assertTrue(result["unattendedRisk"])

    def test_competing_takeovers(self):
        self.interrupted()
        self.do("preflight", owner="C")
        barrier = Barrier(2)

        def take(to):
            db = connect(self.file)
            try:
                barrier.wait(timeout=5)
                return self.do("handoff", db=db, to=to)["reserved"]
            except ValueError:
                return False
            finally:
                db.close()

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(take, ["B", "C"])), 1)
        self.assertEqual(len(self.do("status")["transfers"]), 1)

    def test_generation_prevents_late_receipt_when_owner_returns(self):
        self.interrupted()
        self.do("handoff")
        self.data.update(owner="B", generation=2)
        self.do("release")
        self.do("preflight", owner="A")
        self.do("handoff", to="A")
        self.data.update(owner="A", generation=3)
        self.do("dispatch")
        self.do("begin")
        self.denied("guard", generation=1)
        self.denied("record", generation=1, state="verified")
        self.denied("record", generation=None, state="verified")
        self.denied("guard", now=8000)
        self.do("stop")
        self.denied("guard")

    def test_unmanaged_work_is_not_reassigned(self):
        self.data.pop("kind")
        self.do("claim")
        self.do("record", state="sent")
        self.denied("release")
        self.denied("handoff")
        self.assertRaises(sqlite3.IntegrityError, self.do, "claim", owner="B")

    def test_cap_drop_does_not_deadlock_reserved_work(self):
        for job, owner in [("paper", "A"), ("another", "B")]:
            self.do("preflight", item=job, owner=owner)
            self.do("claim", item=job, owner=owner)
        self.do("dispatch", qualityOK=False)
        self.denied("dispatch", qualityOK=False, item="another", owner="B")
        self.do("begin")
        self.do("record", state="verified")
        self.do("dispatch", qualityOK=False, item="another", owner="B")

    def test_multi_limit_handoff_blocked_at_weekly_reserve(self):
        usage = dict(
            ordinaryUsageAllowed=True,
            rateLimits=dict(
                primary=dict(windowDurationMins=300, usedPercent=20, resetsAt=8000),
                secondary=dict(
                    windowDurationMins=10080, usedPercent=40, resetsAt=90000
                ),
            ),
        )
        self.data.update(
            usage=usage,
            mode="fixed",
            targetMinutes=300,
            reserves={"300": 10, "10080": 30},
        )
        self.interrupted()
        usage["rateLimits"]["secondary"]["usedPercent"] = 70
        self.denied("handoff", now=1010)
        self.assertEqual(self.do("status")["assignments"][0]["state"], "released")
        usage["rateLimits"]["secondary"]["usedPercent"] = 65
        self.do("handoff", now=1020)

    def test_competing_dispatch_and_start(self):
        self.do("preflight")
        self.do("claim")
        barrier = Barrier(2)

        def attempt(op):
            db = connect(self.file)
            try:
                barrier.wait(timeout=5)
                self.do(op, db=db)
                return True
            except ValueError:
                return False
            finally:
                db.close()

        with ThreadPoolExecutor(2) as pool:
            for op in ("dispatch", "begin"):
                self.assertEqual(sum(pool.map(attempt, [op, op])), 1)
