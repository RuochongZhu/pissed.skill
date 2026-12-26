import sys
import tempfile
import pathlib
import sqlite3
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "pissed/scripts"))
from control import connect, handle


class Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = connect(pathlib.Path(self.tmp.name) / "state.sqlite")
        self.addCleanup(self.db.close)
        self.d = dict(
            mode="card",
            n=6,
            ready=6,
            until=6000,
            reserve=10,
            at=1000,
            used=40,
            allowed=True,
            period="week1",
            card=dict(
                account="a",
                id="gift",
                expires=6000,
                status="available",
                free=True,
                eligibleRemaining=10,
                sameAccount=True,
                authorized=True,
                enabled=True,
                redeemTool=True,
            ),
        )

    def op(self, op="plan", at=1000, b="batch", **args):
        d = dict(self.d, at=at, **args)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            return handle(self.db, op, b, d, at)

    def test_fixed_never_claims(self):
        self.d.update(mode="fixed", reset=6000)
        self.assertEqual(self.op(at=5400)["card"], "skip")
        self.assertRaises(ValueError, self.op, "claim-card", 5400)
        self.assertEqual(self.op(at=6000)["work"], "stop")

    def test_fixed_earlier(self):
        self.assertEqual(self.op(mode="fixed", reset=3000)["workSeconds"], 2000)

    def test_parallel(self):
        for i in range(6):
            self.op("claim", item=str(i), owner=str(i))
        self.assertRaises(ValueError, self.op, "claim", item="7", owner="7")
        self.op("record", item="2", state="sent", proof="t2")
        self.op("record", item="2", state="parked", proof="approval")
        self.op("claim", item="7", owner="7")

    def test_repeat(self):
        self.op("claim", item="job", owner="A")
        self.assertRaises(
            sqlite3.IntegrityError, self.op, "claim", item="job", owner="B"
        )

    def test_time(self):
        self.assertEqual(self.op()["cardCheckAt"], 5400)
        self.assertEqual(self.op(at=5399)["card"], "scheduled")
        self.assertEqual(self.op(at=5400)["card"], "claim_once")
        self.assertEqual(self.op(at=6000)["card"], "expired")

    def test_once(self):
        self.op("claim-card", 5400)
        self.assertRaises(ValueError, self.op, "claim-card", 5401, b="other")
        self.op("card-result", 5402, state="unknown")
        self.assertRaises(ValueError, self.op, "claim-card", 5403)
        self.d["card"]["id"] = "second"
        self.assertRaises(ValueError, self.op, "claim-card", 5404)

    def test_no_tools(self):
        for k in [
            "enabled",
            "redeemTool",
            "authorized",
            "sameAccount",
            "eligibleRemaining",
        ]:
            self.assertEqual(
                self.op(at=5400, card=dict(self.d["card"], **{k: None}))["card"],
                "manual_notice",
            )
        self.assertEqual(
            self.op(at=5400, card=dict(self.d["card"], eligibleRemaining=11))["card"],
            "manual_notice",
        )

    def test_missing(self):
        self.assertEqual(self.op(card=None)["parallel"], 0)
        self.assertEqual(
            self.op(at=5400, card=dict(self.d["card"], free=False))["card"],
            "verify_availability",
        )

    def test_stop(self):
        self.op("stop")
        self.assertRaises(ValueError, self.op, "claim-card", 5400)
        self.assertEqual(self.op()["parallel"], 0)

    def test_budget(self):
        self.op()
        self.assertLess(self.op(at=1600, used=70)["parallel"], 6)
        self.assertEqual(self.op(at=1700, used=90)["parallel"], 0)
        self.assertEqual(self.op(at=1800, used=0, period="week2")["parallel"], 6)

    def test_no_usage(self):
        self.assertEqual(self.op(used=None)["parallel"], 0)

    def test_no_card(self):
        self.assertEqual(self.op(mode="deadline")["card"], "skip")


if __name__ == "__main__":
    unittest.main()
