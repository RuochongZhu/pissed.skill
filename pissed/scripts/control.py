"""Local decisions and duplicate protection. Never calls accounts, sends messages, or changes settings."""

import argparse
import hashlib
import json
import math
import os
import sqlite3
import time
import sys
from pathlib import Path


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def number(v):
    return type(v) in (int, float) and math.isfinite(v)


def key(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def connect(path):
    os.umask(0o077)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(str(path), timeout=10)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS slots(batch TEXT,item TEXT,owner TEXT,state TEXT,proof TEXT,at INTEGER,PRIMARY KEY(batch,item));
        CREATE TABLE IF NOT EXISTS cards(ref TEXT PRIMARY KEY,batch TEXT,state TEXT,at INTEGER);
        CREATE TABLE IF NOT EXISTS samples(batch TEXT,at INTEGER,period TEXT,used REAL,PRIMARY KEY(batch,at));
        CREATE TABLE IF NOT EXISTS quota_samples(batch TEXT,minutes INTEGER,at INTEGER,reset INTEGER,used REAL,PRIMARY KEY(batch,minutes,at));
        CREATE TABLE IF NOT EXISTS fixed_windows(batch TEXT PRIMARY KEY,minutes INTEGER,reset INTEGER);
        CREATE TABLE IF NOT EXISTS tuning(batch TEXT PRIMARY KEY,goal INTEGER,changed INTEGER);
        CREATE TABLE IF NOT EXISTS checks(batch TEXT,item TEXT,owner TEXT,desktop INTEGER,ok INTEGER,at INTEGER,proof TEXT,PRIMARY KEY(batch,item,owner));
        CREATE TABLE IF NOT EXISTS managed(batch TEXT,item TEXT,generation INTEGER,kind TEXT,desktop INTEGER,deadline INTEGER,PRIMARY KEY(batch,item));
        CREATE TABLE IF NOT EXISTS transfers(batch TEXT,item TEXT,generation INTEGER,owner TEXT,reason TEXT,proof TEXT,checkpoint TEXT,remaining TEXT,at INTEGER,successor TEXT,taken INTEGER,PRIMARY KEY(batch,item,generation));
        CREATE TABLE IF NOT EXISTS stops(batch TEXT PRIMARY KEY,at INTEGER);
    """)
    return db


def read_windows(usage):
    """Normalize a sanitized get_usage_limits reading without assuming slot order."""
    if not isinstance(usage, dict) or usage.get("ordinaryUsageAllowed") is not True:
        return {}
    limits = usage.get("rateLimitsByLimitId") or {}
    if not isinstance(limits, dict):
        return {}
    bucket = limits.get("codex", usage.get("rateLimits"))
    if not isinstance(bucket, dict) or bucket.get("limitId") not in (None, "codex"):
        return {}
    if bucket.get("spendControlReached") or bucket.get("rateLimitReachedType"):
        return {}
    windows = {}
    for slot in ("primary", "secondary"):
        w = bucket.get(slot)
        if w is None:
            continue
        if not isinstance(w, dict):
            return {}
        minutes, used, reset = (
            w.get("windowDurationMins"),
            w.get("usedPercent"),
            w.get("resetsAt"),
        )
        if not (
            type(minutes) is int
            and minutes > 0
            and minutes not in windows
            and number(used)
            and 0 <= used <= 100
            and type(reset) is int
            and reset > 0
        ):
            return {}
        windows[minutes] = (used, reset)
    return windows


def fixed_window(db, b, d, windows, now):
    # A new period must never silently extend an existing run.
    saved = db.execute(
        "SELECT minutes,reset FROM fixed_windows WHERE batch=?", (b,)
    ).fetchone()
    target = d.get("targetMinutes")
    if saved:
        minutes, reset = saved
        if now >= reset:
            return None, "stop"
        if target not in (None, "next", minutes) or minutes not in windows:
            return None, "check_usage"
        current = windows[minutes][1]
        if current > reset + 2:
            return None, "wrap"
        reset = min(reset, current)
    else:
        if target == "next":
            target = min(windows, key=lambda m: (windows[m][1], m))
        if target is None and len(windows) == 1:
            target = next(iter(windows))
        if target is None and "reset" in d:
            matches = [m for m, (_, r) in windows.items() if r == d["reset"]]
            if len(matches) == 1:
                target = matches[0]
        if target is None:
            return None, "choose_window"
        if type(target) is not int or target not in windows:
            return None, "check_usage"
        minutes = target
        reset = windows[minutes][1]
    if "reset" in d:
        if type(d["reset"]) is not int or abs(d["reset"] - reset) > 2:
            return None, "check_usage"
        reset = min(reset, d["reset"])
    db.execute(
        "INSERT OR REPLACE INTO fixed_windows VALUES(?,?,?)", (b, minutes, reset)
    )
    return (minutes, reset), None


def window_pace(db, b, windows, reserves, floor, until, at, now):
    # Compare fractions of each window's available budget, never raw points across windows.
    readings = []
    for minutes, (used, reset) in sorted(windows.items()):
        horizon = min(until, reset) - now
        reserve = reserves.get(str(minutes), floor)
        remaining = 100 - used
        budget = remaining - reserve
        prev = db.execute(
            "SELECT at,reset,used FROM quota_samples WHERE batch=? AND minutes=? ORDER BY at DESC LIMIT 1",
            (b, minutes),
        ).fetchone()
        if prev and (abs(reset - prev[1]) > 2 or used < prev[2]):
            db.execute(
                "DELETE FROM quota_samples WHERE batch=? AND minutes=?", (b, minutes)
            )
        db.execute(
            "INSERT OR REPLACE INTO quota_samples VALUES (?,?,?,?,?)",
            (b, minutes, at, reset, used),
        )
        first = db.execute(
            "SELECT at,used FROM quota_samples WHERE batch=? AND minutes=? AND at BETWEEN ? AND ? ORDER BY at LIMIT 1",
            (b, minutes, at - 900, at - 300),
        ).fetchone()
        item = dict(
            minutes=minutes,
            resetsAt=reset,
            remaining=remaining,
            reserve=reserve,
            targetPerHour=round(max(0, budget) * 3600 / horizon, 2),
        )
        if first and budget > 0:
            rate = max(0, (used - first[1]) / (at - first[0]))
            item.update(
                pointsPerHour=round(rate * 3600, 2),
                projectedRemaining=round(max(0, remaining - rate * horizon), 2),
                pressure=rate * horizon / budget,
            )
        readings.append(item)
    return readings


def plan(db, b, d, now):
    n = d["n"]
    require(type(n) is int and n > 0, "N must be positive")
    ceiling = d.get("maxN", n)
    ready = d.get("ready", 0)
    require(type(ceiling) is int and ceiling >= n, "maxN must be at least n")
    require(
        type(ready) is int and ready >= 0,
        "ready must be a count of independent work items",
    )
    mode = d["mode"]
    require(mode in ("fixed", "card", "deadline"), "unknown reset mode")
    until = d.get("until")
    require(type(until) is int, "use epoch seconds for until")
    floor = d.get("reserve", 10)
    require(number(floor) and 0 <= floor <= 100, "invalid reserve")
    lead = d.get("lead", 600)
    require(type(lead) is int and lead > 0, "invalid lead seconds")
    out = dict(parallel=0, card="skip", work="hold", nextCheckSeconds=300)
    if db.execute("SELECT 1 FROM stops WHERE batch=?", (b,)).fetchone():
        return dict(out, work="stopped")
    multi = "usage" in d
    bound = db.execute("SELECT reset FROM fixed_windows WHERE batch=?", (b,)).fetchone()
    if bound:
        if now >= bound[0]:
            return dict(out, work="stop")
        if not multi or mode != "fixed":
            return dict(out, work="check_usage")
    if mode == "fixed" and not multi:
        reset = d.get("reset")
        require(type(reset) is int, "fixed mode needs confirmed resetsAt")
        until = min(until, reset)
    if mode == "card":
        c = d.get("card") or {}
        if not (c.get("id") and c.get("account") and type(c.get("expires")) is int):
            return dict(out, card="missing_verify_or_replan")
        ref = key(c["account"], c["id"])
        exp = c["expires"]
        until = min(until, exp)
        out.update(cardCheckAt=exp - lead, expiry=exp)
        prev = db.execute("SELECT state FROM cards WHERE ref=?", (ref,)).fetchone()
        if prev:
            return dict(out, card="already_" + prev[0], work="reconcile")
        if db.execute("SELECT 1 FROM cards WHERE batch=?", (b,)).fetchone():
            return dict(out, card="no_substitution", work="reconcile")
        if now >= exp:
            return dict(out, card="expired", work="stop")
        if c.get("status") != "available" or c.get("free") is not True:
            return dict(out, card="verify_availability")
        if now < exp - lead:
            out["card"] = "scheduled" if exp - lead <= until else "outside_work_window"
            if c.get("redeemTool") is not True or c.get("enabled") is not True:
                out["earlyWarning"] = "automatic_redemption_unconfirmed"
            out["nextCheckSeconds"] = min(300, exp - lead - now)
        elif now <= until:
            # The official tool makes the final eligibility decision.
            eligible = c.get("eligibleRemaining")
            problems = []
            if not (number(eligible) and 0 <= eligible <= 10):
                problems.append("eligibility")
            for field in ("sameAccount", "authorized", "enabled", "redeemTool"):
                if c.get(field) is not True:
                    problems.append(field)
            if not number(d.get("at")) or not 0 <= now - d["at"] <= 60:
                problems.append("stale")
            if problems:
                return dict(out, work="wrap", card="manual_notice", reasons=problems)
            return dict(out, work="wrap", card="claim_once")
    if now >= until:
        return dict(out, work="stop")
    if mode == "card" and out["cardCheckAt"] <= until:
        until = min(until, out["cardCheckAt"])
    left = until - now
    out.update(
        workSeconds=left, nextCheckSeconds=max(1, min(out["nextCheckSeconds"], left))
    )
    if not number(d.get("at")) or not 0 <= now - d["at"] <= 120:
        return dict(out, work="refresh_sample")
    observed = db.execute(
        "SELECT DISTINCT minutes FROM quota_samples WHERE batch=?", (b,)
    ).fetchall()
    if observed and not multi:
        return dict(out, work="check_usage")
    if multi:
        windows = read_windows(d["usage"])
        out["availableMinutes"] = sorted(windows)
        if not windows or any(m not in windows for (m,) in observed):
            return dict(out, work="check_usage")
        reserves = d.get("reserves", {})
        require(
            isinstance(reserves, dict)
            and all(
                k in {str(m) for m in windows} and number(v) and 0 <= v <= 100
                for k, v in reserves.items()
            ),
            "invalid window reserves",
        )
        if any(r <= now for _, r in windows.values()):
            return dict(out, work="refresh_sample")
        if db.execute(
            "SELECT 1 FROM quota_samples WHERE batch=? AND at>? LIMIT 1", (b, d["at"])
        ).fetchone():
            return dict(out, work="refresh_sample")
        if mode == "fixed":
            selected, error = fixed_window(db, b, d, windows, now)
            if error:
                return dict(out, work=error)
            minutes, reset = selected
            until = min(until, reset)
            out.update(targetMinutes=minutes, reset=reset)
        left = until - now
        if left <= 0:
            return dict(out, work="stop")
        out.update(
            workSeconds=left,
            nextCheckSeconds=min(
                out["nextCheckSeconds"], left, min(r - now for _, r in windows.values())
            ),
        )
        readings = window_pace(db, b, windows, reserves, floor, until, d["at"], now)
        out["windows"] = readings
        out["workUntil"] = until
        out["nextResetAt"] = min(r for _, r in windows.values())
        budget = min(i["remaining"] - i["reserve"] for i in readings)
        critical = max(
            readings,
            key=lambda i: (
                i["remaining"] <= i["reserve"],
                i.get("pressure", -1),
                i["reserve"] - i["remaining"],
            ),
        )
        out["limitingMinutes"] = critical["minutes"]
        out.update(
            {
                k: critical[k]
                for k in (
                    "remaining",
                    "targetPerHour",
                    "pointsPerHour",
                    "projectedRemaining",
                )
                if k in critical
            }
        )
        ratio = critical.get("pressure")
        can_grow = all("pressure" in i for i in readings)
        if budget <= 0:
            blockers = [i for i in readings if i["remaining"] <= i["reserve"]]
            out["reserveReachedMinutes"] = [i["minutes"] for i in blockers]
            recheck = max(i["resetsAt"] for i in blockers)
            if recheck < until:
                out["recheckAt"] = recheck
    else:
        used = d.get("used")
        if not (
            number(used)
            and 0 <= used <= 100
            and d.get("period")
            and d.get("allowed") is True
        ):
            return dict(out, work="check_usage")
        period = str(d["period"])
        latest = db.execute(
            "SELECT period,used,at FROM samples WHERE batch=? ORDER BY at DESC LIMIT 1",
            (b,),
        ).fetchone()
        if latest and (period != latest[0] or used < latest[1]):
            db.execute("DELETE FROM samples WHERE batch=?", (b,))
            db.execute("DELETE FROM tuning WHERE batch=?", (b,))
        db.execute(
            "INSERT OR REPLACE INTO samples VALUES(?,?,?,?)", (b, now, period, used)
        )
        first = db.execute(
            "SELECT at,used FROM samples WHERE batch=? AND at BETWEEN ? AND ? ORDER BY at LIMIT 1",
            (b, now - 900, now - 300),
        ).fetchone()
        remaining = 100 - used
        out["remaining"] = remaining
        budget = remaining - floor
        can_grow = True
    if budget <= 0 or left <= 60:
        return dict(out, work="wrap")
    # Store a target, not a count of windows. A stalled or parked window
    # must not be mistaken for a worker that can pick up new work.
    row = db.execute("SELECT goal, changed FROM tuning WHERE batch=?", (b,)).fetchone()
    cap, changed = row if row else (n, now)
    cap = min(cap, ceiling)
    reason = "hold" if row else "initial"
    if not multi:
        target = budget * 3600 / left
        out["targetPerHour"] = round(target, 2)
        ratio = None
    if not multi and first:
        rate = max(0, (used - first[1]) / (now - first[0]))
        out.update(
            pointsPerHour=round(rate * 3600, 2),
            projectedRemaining=round(max(0, remaining - rate * left), 2),
        )
        ratio = rate * 3600 / target
    if ratio is not None:
        if ratio > 1.2 and now - changed >= 300:
            cap = max(1, math.floor(cap / ratio))
            changed = now
            reason = "over_pace"
        elif (
            ratio < 0.8
            and now - changed >= 300
            and left > 600
            and can_grow
            and budget > 2
        ):
            # An empty queue, a failed review or an unknown report never
            # justifies opening more chats, even at zero measured usage.
            if ready and d.get("qualityOK") is True and cap < ceiling:
                cap = min(ceiling, cap + min(2, ready))
                changed = now
                reason = "under_pace"
            else:
                reason = "review_capacity"
        projected = (
            min(
                (
                    item["projectedRemaining"]
                    for item in readings
                    if item["minutes"] in (300, 10080) and "projectedRemaining" in item
                ),
                default=None,
            )
            if multi
            else out["projectedRemaining"]
        )
        if (
            mode == "card"
            and out["card"] == "scheduled"
            and projected is not None
            and projected > 10
        ):
            out["warn"] = "assistant_threshold_may_not_be_met"
    if d.get("qualityOK") is False:
        cap = 1
        changed = now
        reason = "review_only"
    db.execute("INSERT OR REPLACE INTO tuning VALUES(?,?,?)", (b, cap, changed))
    if left <= 300 or budget <= 2:
        cap = 1
        reason = "finish"
    active = db.execute(
        "SELECT count(*) FROM slots WHERE batch=? AND state IN ('reserved','sending','sent','received','unknown')",
        (b,),
    ).fetchone()[0]
    return dict(
        out,
        work="short_tasks" if left <= 300 else "run",
        parallel=cap,
        active=active,
        start=min(ready, max(0, cap - active)),
        drain=max(0, active - cap),
        reason=reason,
    )


def label(value):
    return isinstance(value, str) and bool(value) and value.strip() == value


def preflight(db, b, d, now):
    """Record a worker's real read-only check. Flags never grant permission."""
    owner, item, desktop = d["owner"], d["item"], d["desktop"]
    require(label(owner) and label(item) and type(desktop) is bool, "invalid preflight")
    power = None
    if sys.platform == "darwin":
        from mac_desktop import probe

        power = probe()
    locked = desktop and power and power["first_blocked"] == "session_lock"
    ok = bool(
        not locked
        and label(d.get("proof"))
        and d.get("accessible") is True
        and d.get("authorized") is True
    )
    db.execute(
        "INSERT OR REPLACE INTO checks VALUES(?,?,?,?,?,?,?)",
        (
            b,
            item,
            owner,
            desktop,
            ok,
            now,
            d.get("proof") if ok else "blocked or unconfirmed",
        ),
    )
    return dict(
        readyNow=ok,
        power=power,
        unattendedRisk=power["desktop_risk" if desktop else "host_risk"]
        if power
        else None,
    )


def checked(db, b, item, owner, desktop, now, since=0):
    row = db.execute(
        "SELECT at FROM checks WHERE batch=? AND item=? AND owner=? AND desktop=? AND ok=1",
        (b, item, owner, desktop),
    ).fetchone()
    require(
        row and since <= row[0] <= now and now - row[0] <= 300,
        "fresh worker preflight required",
    )


def assignment(db, b, d):
    row = db.execute(
        """SELECT s.owner,s.state,m.generation,m.kind,m.desktop,m.deadline,s.at
         FROM slots s JOIN managed m USING(batch,item) WHERE s.batch=? AND s.item=?""",
        (b, d["item"]),
    ).fetchone()
    require(
        row
        and row[0] == d.get("owner")
        and type(d.get("generation")) is int
        and row[2] == d["generation"],
        "stale or missing assignment",
    )
    return row


def move(db, b, d, now, state, proof, new_owner=None):
    require(label(proof), "missing evidence")
    require(
        db.execute(
            """UPDATE slots SET state=?,proof=?,at=?,owner=?
        WHERE batch=? AND item=? AND owner=? AND EXISTS
        (SELECT 1 FROM managed WHERE batch=? AND item=? AND generation=?)""",
            (
                state,
                proof,
                now,
                new_owner or d["owner"],
                b,
                d["item"],
                d["owner"],
                b,
                d["item"],
                d["generation"],
            ),
        ).rowcount
        == 1,
        "assignment changed",
    )


def continuity(db, op, b, d, now):
    owner, state, g, kind, desktop, end, last = assignment(db, b, d)
    item = d["item"]
    if op == "release":
        require(
            kind in ("research", "local")
            and state in ("received", "sent", "sending", "reserved"),
            "not transferable",
        )
        reason = d.get("reason")
        require(
            reason in ("worker_failed", "window_blocked", "worker_cancelled"),
            "need a confirmed worker-specific interruption",
        )
        require(
            d.get("stopped") is True
            and d.get("noInFlight") is True
            and d.get("reconciled") is True,
            "unconfirmed stop or effects",
        )
        require(
            label(d.get("checkpoint")) and label(d.get("remaining")),
            "missing checkpoint or remaining work",
        )
        move(db, b, d, now, "released", d["proof"])
        db.execute(
            "INSERT INTO transfers VALUES(?,?,?,?,?,?,?,?,?,NULL,NULL)",
            (
                b,
                item,
                g,
                owner,
                reason,
                d["proof"],
                d["checkpoint"],
                d["remaining"],
                now,
            ),
        )
        # No preflight from before release can be reused, even in the same second.
        db.execute("DELETE FROM checks WHERE batch=? AND item=?", (b, item))
        return dict(released=True, sent=False)
    require(
        now < end
        and not db.execute("SELECT 1 FROM stops WHERE batch=?", (b,)).fetchone(),
        "expired or stopped",
    )
    if op == "handoff":
        target = d["to"]
        require(
            state == "released" and label(target) and target != owner,
            "not released or invalid target",
        )
        checked(db, b, item, target, desktop, now, last)
        require(
            d.get("qualityOK") is True,
            "check deadline and review",
        )
        p = plan(db, b, d, now)
        require(
            p.get("start", 0) > 0 and 60 < p["workSeconds"] <= end - now,
            "new work suspended",
        )
        available(db, b, target)
        checkpoint, remaining = db.execute(
            "SELECT checkpoint,remaining FROM transfers WHERE batch=? AND item=? AND generation=?",
            (b, item, g),
        ).fetchone()
        move(db, b, d, now, "reserved", "resume from checkpoint", target)
        db.execute(
            "UPDATE transfers SET successor=?,taken=? WHERE batch=? AND item=? AND generation=?",
            (target, now, b, item, g),
        )
        db.execute(
            "UPDATE managed SET generation=generation+1,deadline=min(deadline,?) WHERE batch=? AND item=?",
            (now + p["workSeconds"], b, item),
        )
        return dict(
            reserved=True,
            owner=target,
            generation=g + 1,
            sent=False,
            checkpoint=checkpoint,
            remaining=remaining,
        )
    if op in ("dispatch", "begin"):
        checked(db, b, item, owner, desktop, now)
        if op == "dispatch":
            require(state == "reserved", "already dispatched")
            p = plan(db, b, d, now)
            # When the cap drops, reserved jobs can still start one at a time.
            in_progress = db.execute(
                "SELECT count(*) FROM slots WHERE batch=? AND state IN ('sending','sent','received','unknown')",
                (b,),
            ).fetchone()[0]
            require(
                p["work"] in ("run", "short_tasks")
                and in_progress < p["parallel"]
                and now + p["workSeconds"] <= end,
                "dispatch suspended",
            )
            db.execute(
                "UPDATE managed SET deadline=min(deadline,?) WHERE batch=? AND item=?",
                (now + p["workSeconds"], b, item),
            )
            move(db, b, d, now, "sending", "single dispatch permit")
            return dict(sendOnce=True)
        require(
            state in ("sending", "sent"), "worker already started or not dispatched"
        )
        move(db, b, d, now, "received", d["proof"])
        return dict(startOnce=True)
    require(state == "received", "not executing")
    if desktop:
        checked(db, b, item, owner, desktop, now)
    return dict(current=True)


def available(db, b, owner):
    require(
        not db.execute(
            """SELECT 1 FROM slots WHERE batch=? AND owner=?
        AND state IN ('reserved','sending','sent','received','unknown')""",
            (b, owner),
        ).fetchone(),
        "capacity or owner busy",
    )


def handle(db, op, b, d, now):
    require(isinstance(b, str) and b.strip(), "empty batch")
    if op == "preflight":
        return preflight(db, b, d, now)
    if op in ("release", "handoff", "dispatch", "begin", "guard"):
        return continuity(db, op, b, d, now)
    if op == "stop":
        db.execute("INSERT OR IGNORE INTO stops VALUES(?,?)", (b, now))
        return {"stopped": True}
    if op == "status":

        def records(query):
            rows = db.execute(query, (b,))
            keys = [c[0] for c in rows.description]
            return [dict(zip(keys, row)) for row in rows]

        return {
            "stopped": bool(
                db.execute("SELECT 1 FROM stops WHERE batch=?", (b,)).fetchone()
            ),
            "items": db.execute(
                "SELECT item,owner,state,proof,at FROM slots WHERE batch=? ORDER BY at",
                (b,),
            ).fetchall(),
            "assignments": records(
                "SELECT item,owner,generation,state,kind,desktop,deadline FROM slots JOIN managed USING(batch,item) WHERE batch=?"
            ),
            "transfers": records(
                "SELECT item,generation,owner,reason,proof,checkpoint,remaining,at,successor,taken FROM transfers WHERE batch=? ORDER BY at,generation"
            ),
            "cardStates": db.execute(
                "SELECT state,at FROM cards WHERE batch=?", (b,)
            ).fetchall(),
        }
    if op in ("plan", "claim-card", "claim"):
        p = plan(db, b, d, now)
        if op == "plan":
            return p
        if op == "claim-card":
            require(p["card"] == "claim_once", "not eligible for a single attempt")
            c = d["card"]
            require(
                not db.execute("SELECT 1 FROM cards WHERE batch=?", (b,)).fetchone(),
                "one card per batch",
            )
            db.execute(
                "INSERT INTO cards VALUES(?,?,?,?)",
                (key(c["account"], c["id"]), b, "pending", now),
            )
            return {"reserved": True, "redeemed": False}
        require(p.get("start", 0) > 0, "new work suspended")
        item = d["item"]
        owner = d["owner"]
        require(label(item) and label(owner), "empty item or owner")
        available(db, b, owner)
        if "kind" in d:
            require(
                d["kind"] in ("research", "local", "external")
                and type(d["desktop"]) is bool,
                "invalid work type",
            )
            checked(db, b, item, owner, d["desktop"], now)
        db.execute(
            "INSERT INTO slots VALUES(?,?,?,?,?,?)",
            (b, item, owner, "reserved", "", now),
        )
        if "kind" in d:
            db.execute(
                "INSERT INTO managed VALUES(?,?,?,?,?,?)",
                (b, item, 1, d["kind"], d["desktop"], now + p["workSeconds"]),
            )
            return dict(reserved=True, sent=False, owner=owner, generation=1)
        return {"reserved": True, "sent": False}
    if op == "card-result":
        require(d["state"] in ("verified", "unknown", "failed"), "invalid state")
        require(
            db.execute(
                "UPDATE cards SET state=?,at=? WHERE batch=? AND state='pending'",
                (d["state"], now, b),
            ).rowcount
            == 1,
            "no pending attempt",
        )
        return {"recorded": True}
    if op == "record":
        row = db.execute(
            "SELECT state FROM slots WHERE batch=? AND item=?", (b, d["item"])
        ).fetchone()
        edges = {
            "reserved": ["sent", "unknown", "abandoned"],
            "sent": ["received", "verified", "unknown", "abandoned", "parked"],
            "received": ["verified", "unknown", "abandoned", "parked"],
            "unknown": ["received", "verified", "abandoned", "parked"],
            "parked": ["verified", "unknown", "abandoned"],
        }
        if db.execute(
            "SELECT 1 FROM managed WHERE batch=? AND item=?", (b, d["item"])
        ).fetchone():
            state = assignment(db, b, d)[1]
            # A worker's begin receipt can win the race with the transport acknowledgement.
            if state == "received" and d["state"] == "sent":
                return dict(recorded=False, received=True)
            edges = {
                "reserved": ["abandoned"],
                "sending": ["sent", "unknown", "abandoned"],
                "sent": ["unknown", "abandoned", "verified"],
                "received": ["verified", "unknown", "abandoned", "parked"],
                "parked": ["verified", "unknown", "abandoned"],
                "unknown": ["verified", "abandoned"],
                "released": ["verified", "abandoned"],
            }
            require(d["state"] in edges.get(state, []), "invalid managed receipt")
            move(db, b, d, now, d["state"], d["proof"])
            return dict(recorded=True)
        require(
            row and d["state"] in edges.get(row[0], []) and d.get("proof"),
            "invalid receipt",
        )
        db.execute(
            "UPDATE slots SET state=?,proof=?,at=? WHERE batch=? AND item=?",
            (d["state"], d["proof"], now, b, d["item"]),
        )
        return {"recorded": True}
    raise ValueError("unknown action")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=[
            "plan",
            "claim",
            "preflight",
            "release",
            "handoff",
            "dispatch",
            "begin",
            "guard",
            "record",
            "status",
            "stop",
            "claim-card",
            "card-result",
        ],
    )
    parser.add_argument("batch")
    parser.add_argument("--db", default="work/pissed/control.sqlite")
    a = parser.parse_args()
    try:
        payload = {} if a.action in ("stop", "status") else json.load(sys.stdin)
        with connect(a.db) as conn:
            conn.execute("BEGIN IMMEDIATE")
            result = handle(conn, a.action, a.batch, payload, int(time.time()))
        print(json.dumps(result, ensure_ascii=False))
    except (sqlite3.Error, ValueError, KeyError, TypeError, OSError) as e:
        sys.exit("未执行 " + str(e))
