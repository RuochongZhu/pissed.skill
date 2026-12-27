"""Read-only macOS desktop preflight. Run in the intended GUI user's context."""

import json
import re
import subprocess
import time
from check import analyze


def read(*args):
    try:
        return subprocess.check_output(
            args, stderr=subprocess.STDOUT, timeout=5, text=True
        ).strip()
    except (OSError, subprocess.SubprocessError, UnicodeError):
        return ""


def number(value):
    return int(value) if re.fullmatch(r"[0-9]{1,10}", value) else None


def probe(run=read):
    def pref(key, host=False):
        scope = ["-currentHost"] if host else []
        return number(
            run("/usr/bin/defaults", *scope, "read", "com.apple.screensaver", key)
        )

    host, user = pref("idleTime", True), pref("idleTime")
    delay = pref("askForPasswordDelay")
    policy = run("/usr/sbin/sysadminctl", "-screenLock", "status")
    match = re.search(r"screenLock delay is (immediate|\d+ seconds?)\b", policy, re.I)
    if match:
        delay = 0 if match[1].lower() == "immediate" else int(match[1].split()[0])
    assertions = run("/usr/bin/pmset", "-g", "assertions")

    def assertion(key):
        flag = re.search(r"^\s*" + key + r"\s+([01])\s*$", assertions, re.M)
        return flag[1] == "1" if flag else None

    lid = run("/usr/sbin/ioreg", "-r", "-k", "AppleClamshellState", "-d", "1")
    lid_flag = re.search(r'"AppleClamshellState"\s*=\s*(Yes|No|1|0)', lid)
    closed = lid_flag[1] in ("Yes", "1") if lid_flag else None
    power = run("/usr/bin/pmset", "-g", "batt")
    source = re.search(r"Now drawing from '(AC Power|Battery Power|UPS Power)'", power)
    source = source.group(1) if source else None
    profiles = {}
    current = None
    for line in run("/usr/bin/pmset", "-g", "custom").splitlines():
        line = line.strip()
        if line.endswith(":"):
            current = profiles.setdefault(line[:-1], {})
        elif current is not None:
            fields = line.split()
            if len(fields) >= 2 and fields[0] in ("sleep", "displaysleep"):
                current[fields[0]] = number(fields[1])
    session = run("/usr/sbin/ioreg", "-n", "Root", "-d1")
    locks = re.findall(r'"CGSSessionScreenIsLocked"\s*=\s*(Yes|No|1|0)', session)
    locked = any(v in ("Yes", "1") for v in locks) if locks else None
    active = profiles.get(source, {})

    def timer(value):
        return "unknown" if value is None else "ok" if value == 0 else "mismatch"

    saver = timer(host if host is not None else user)
    if host is not None and user is not None and host != user:
        saver = "unknown"
    result = analyze(
        [
            (
                "session_lock",
                "blocked" if locked else "unknown" if locked is None else "ok",
            ),
            ("screen_saver", saver),
            ("display_sleep", timer(active.get("displaysleep"))),
            ("system_sleep", timer(active.get("sleep"))),
        ]
    )
    result["first_blocked"] = "session_lock" if locked else None
    result["timer_risks"] = [k for k, v in result["checks"].items() if v == "mismatch"]
    result["evidence"] = dict(
        host_idle_seconds=host,
        user_idle_seconds=user,
        password_delay_seconds=delay,
        power_source=source,
        profiles_minutes=profiles,
        lock_flag=locked,
        lid_closed=closed,
        idle_sleep_prevented=assertion("PreventUserIdleSystemSleep"),
        system_sleep_prevented=assertion("PreventSystemSleep"),
    )
    result["checkedAt"] = int(time.time())
    result["host_risk"] = active.get("sleep") != 0 or closed is True
    result["desktop_risk"] = (
        result["host_risk"] or result["first_unverified"] is not None or delay is None
    )
    result["requires_live_window_check"] = True
    return result


if __name__ == "__main__":
    print(json.dumps(probe(), indent=2))
