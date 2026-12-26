"""Local decisions and duplicate protection. Never calls accounts, sends messages, or changes settings."""

import argparse
import hashlib
import json
import math
import os
import sqlite3
import time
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
        CREATE TABLE IF NOT EXISTS tuning(batch TEXT PRIMARY KEY,goal INTEGER,changed INTEGER);
        CREATE TABLE IF NOT EXISTS stops(batch TEXT PRIMARY KEY,at INTEGER);
    """)
    return db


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
    if mode == "fixed":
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
    db.execute("INSERT OR REPLACE INTO samples VALUES(?,?,?,?)", (b, now, period, used))
    first = db.execute(
        "SELECT at,used FROM samples WHERE batch=? AND at BETWEEN ? AND ? ORDER BY at LIMIT 1",
        (b, now - 900, now - 300),
    ).fetchone()
    remaining = 100 - used
    out["remaining"] = remaining
    if remaining <= floor or left <= 60:
        return dict(out, work="wrap")
    # Store a target, not a count of windows. A stalled or parked window
    # must not be mistaken for a worker that can pick up new work.
    row = db.execute("SELECT goal, changed FROM tuning WHERE batch=?", (b,)).fetchone()
    cap, changed = row if row else (n, now)
    cap = min(cap, ceiling)
    reason = "hold" if row else "initial"
    target = (remaining - floor) * 3600 / left
    out["targetPerHour"] = round(target, 2)
    if first:
        rate = max(0, (used - first[1]) / (now - first[0]))
        out.update(
            pointsPerHour=round(rate * 3600, 2),
            projectedRemaining=round(max(0, remaining - rate * left), 2),
        )
        ratio = rate * 3600 / target
        if ratio > 1.2 and now - changed >= 300:
            cap = max(1, math.floor(cap / ratio))
            changed = now
            reason = "over_pace"
        elif (
            ratio < 0.8
            and now - changed >= 300
            and left > 600
            and remaining - floor > 2
        ):
            # An empty queue, a failed review or an unknown report never
            # justifies opening more chats, even at zero measured usage.
            if ready and d.get("qualityOK") is True and cap < ceiling:
                cap = min(ceiling, cap + min(2, ready))
                changed = now
                reason = "under_pace"
            else:
                reason = "review_capacity"
        if (
            mode == "card"
            and out["card"] == "scheduled"
            and out["projectedRemaining"] > 10
        ):
            out["warn"] = "assistant_threshold_may_not_be_met"
    if d.get("qualityOK") is False:
        cap = 1
        changed = now
        reason = "review_only"
    db.execute("INSERT OR REPLACE INTO tuning VALUES(?,?,?)", (b, cap, changed))
    if left <= 300 or remaining - floor <= 2:
        cap = 1
        reason = "finish"
    active = db.execute(
        "SELECT count(*) FROM slots WHERE batch=? AND state IN ('reserved','sent','received','unknown')",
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


def handle(db, op, b, d, now):
    require(isinstance(b, str) and b.strip(), "empty batch")
    if op == "stop":
        db.execute("INSERT OR IGNORE INTO stops VALUES(?,?)", (b, now))
        return {"stopped": True}
    if op == "status":
        return {
            "stopped": bool(
                db.execute("SELECT 1 FROM stops WHERE batch=?", (b,)).fetchone()
            ),
            "items": db.execute(
                "SELECT item,owner,state,proof,at FROM slots WHERE batch=? ORDER BY at",
                (b,),
            ).fetchall(),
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
        require(item and owner, "empty item or owner")
        busy = db.execute(
            "SELECT owner FROM slots WHERE batch=? AND state IN ('reserved','sent','received','unknown')",
            (b,),
        ).fetchall()
        require(
            len(busy) < p["parallel"] and (owner,) not in busy, "capacity or owner busy"
        )
        db.execute(
            "INSERT INTO slots VALUES(?,?,?,?,?,?)",
            (b, item, owner, "reserved", "", now),
        )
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
    import sys

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "action",
        choices=[
            "plan",
            "claim",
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
