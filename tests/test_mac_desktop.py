import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "pissed/scripts"))
import unittest
from mac_desktop import probe


def sample(host="1200", user="", lock="No", sleep="0", power="AC Power"):
    def run(*args):
        if args[-1] == "idleTime":
            return host if "-currentHost" in args else user
        return {
            "askForPasswordDelay": "0",
            "batt": f"Now drawing from '{power}'",
            "custom": f"Battery Power:\n displaysleep 5\n sleep 2\nAC Power:\n displaysleep 0\n sleep {sleep}",
            "-d1": f'"CGSSessionScreenIsLocked"={lock}',
        }.get(args[-1], "")

    return probe(run)


class DesktopTests(unittest.TestCase):
    def test_idle_lock_risk_despite_display_never(self):
        result = sample()
        self.assertEqual(result["timer_risks"], ["screen_saver"])
        self.assertEqual(result["evidence"]["password_delay_seconds"], 0)
        self.assertIsNone(result["first_blocked"])

    def test_locked(self):
        self.assertEqual(sample(host="0", lock="Yes")["first_blocked"], "session_lock")

    def test_missing_and_conflict(self):
        self.assertEqual(set(probe(lambda *args: "")["checks"].values()), {"unknown"})
        self.assertEqual(sample(user="0")["checks"]["screen_saver"], "unknown")

    def test_power(self):
        self.assertEqual(sample(host="0", sleep="1")["timer_risks"], ["system_sleep"])
        self.assertEqual(
            sample(host="0", power="Battery Power")["timer_risks"],
            ["display_sleep", "system_sleep"],
        )
        self.assertFalse(sample(host="0")["grants_authorization"])


class PowerTests(unittest.TestCase):
    def test_assertions_do_not_erase_timers(self):
        result = probe(
            lambda *args: {
                "status": "screenLock delay is immediate",
                "batt": "Now drawing from 'AC Power'",
                "custom": "AC Power:\n sleep 1\n displaysleep 0",
                "1": '"AppleClamshellState" = No',
                "assertions": "PreventUserIdleSystemSleep 1\nPreventSystemSleep 0",
            }.get(args[-1], "")
        )
        self.assertTrue(result["host_risk"])
        self.assertEqual(result["timer_risks"], ["system_sleep"])
        self.assertEqual(result["evidence"]["password_delay_seconds"], 0)
        self.assertTrue(result["evidence"]["idle_sleep_prevented"])
        self.assertFalse(result["evidence"]["system_sleep_prevented"])
        self.assertFalse(result["evidence"]["lid_closed"])

    def test_unknown_and_conflicting_values_warn(self):
        self.assertTrue(probe(lambda *args: "")["host_risk"])
        self.assertTrue(sample(host="0", user="30")["desktop_risk"])
        self.assertFalse(sample(host="0")["desktop_risk"])


if __name__ == "__main__":
    unittest.main()
