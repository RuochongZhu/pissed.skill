import sys
import pathlib
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "pissed/scripts"))
from control import connect, handle
from check import analyze


class Pacing(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = connect(pathlib.Path(tmp.name) / "test.sqlite")
        self.addCleanup(self.db.close)

    def tick(self, at, used, op="plan", **kw):
        sample = dict(
            mode="deadline",
            until=8200,
            n=2,
            maxN=6,
            ready=8,
            qualityOK=True,
            period="week",
            used=used,
            allowed=True,
            at=at,
        )
        sample.update(kw)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return handle(self.db, op, "run", sample, at)

    def test_scale_and_cooldown(self):
        self.assertEqual(self.tick(1000, 20)["parallel"], 2)
        self.assertEqual(self.tick(1300, 21)["parallel"], 4)
        self.assertEqual(self.tick(1300, 21)["parallel"], 4)
        self.assertEqual(self.tick(1400, 21)["parallel"], 4)
        self.assertEqual(self.tick(1600, 22)["parallel"], 6)
        self.assertEqual(self.tick(1900, 23)["parallel"], 6)
        self.assertEqual(self.tick(2200, 62)["parallel"], 1)

    def test_quality(self):
        self.tick(1000, 20)
        self.assertEqual(self.tick(1300, 21, qualityOK=False)["parallel"], 1)
        self.assertEqual(self.tick(1600, 22, qualityOK=None)["parallel"], 1)

    def test_no_filler(self):
        self.tick(1000, 20)
        self.assertEqual(self.tick(1300, 20, ready=0)["start"], 0)
        self.assertRaises(
            ValueError, self.tick, 1300, 20, "claim", ready=0, item="A", owner="A"
        )
        self.assertEqual(self.tick(1600, 20, ready=1)["parallel"], 3)

    def test_respect_cap(self):
        self.tick(1000, 20)
        self.assertEqual(self.tick(1300, 20, maxN=2)["parallel"], 2)

    def test_drain_does_not_cancel(self):
        for k in ["A", "B"]:
            self.tick(1000, 20, "claim", item=k, owner=k)
        r = self.tick(1300, 60)
        self.assertEqual((r["active"], r["start"], r["drain"]), (2, 0, 1))
        self.assertEqual(len(self.tick(1300, 60, "status")["items"]), 2)

    def test_receipt_required(self):
        self.tick(1000, 20, "claim", item="compose", owner="A")
        self.assertRaises(
            ValueError,
            self.tick,
            1000,
            20,
            "record",
            item="compose",
            state="verified",
            proof="no receipt",
        )

    def test_failed_review_does_not_immediately_reopen(self):
        self.tick(1000, 20)
        self.tick(1300, 21)
        self.tick(1600, 22, qualityOK=False)
        self.assertEqual(self.tick(1601, 22)["parallel"], 1)
        self.assertEqual(self.tick(1900, 23)["parallel"], 3)

    def test_unknown_queue_is_empty(self):
        data = dict(
            n=2, mode="deadline", until=6000, period="x", allowed=True, at=1000, used=10
        )
        self.assertEqual(handle(self.db, "plan", "new", data, 1000)["start"], 0)
        self.assertEqual(
            handle(self.db, "plan", "new", data, 1121)["work"], "refresh_sample"
        )

    def test_last_minutes(self):
        self.assertEqual(self.tick(8000, 20)["parallel"], 1)
        self.assertEqual(self.tick(8150, 20)["parallel"], 0)
        self.assertEqual(self.tick(8200, 20)["work"], "stop")

    def test_block_is_not_denial(self):
        p = analyze([("one", "ok"), ("two", "blocked")])
        self.assertEqual(p["permission_denied"], [])
        self.assertFalse(p["grants_authorization"])

    def test_user_steps(self):
        p = analyze([("a", "mock"), ("b", "unknown"), ("next", "denied")])
        self.assertEqual((p["first_unverified"], p["first_blocked"]), ("a", "next"))
        self.assertRaises(ValueError, analyze, [("a", "ok"), ("a", "denied")])
