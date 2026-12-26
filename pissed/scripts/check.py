"""Summarize caller-defined preflight steps without touching any external resource."""

import argparse
import json

STATES = {"ok", "blocked", "denied", "approval", "mismatch", "unknown", "mock"}


def analyze(steps):
    checks = {}
    for name, status in steps:
        if not name.strip() or name in checks or status not in STATES:
            raise ValueError("Expected unique, non-empty step IDs and known states")
        checks[name] = status
    if not checks:
        raise ValueError("At least one step is required")
    return {
        "checks": checks,
        "first_unverified": next((s for s, v in checks.items() if v != "ok"), None),
        "first_blocked": next(
            (s for s, v in checks.items() if v not in ("ok", "unknown", "mock")), None
        ),
        "permission_denied": [s for s, v in checks.items() if v == "denied"],
        "grants_authorization": False,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("steps", nargs="+", metavar="step=status")
    args = parser.parse_args()
    try:
        result = analyze(s.split("=", 1) for s in args.steps)
    except ValueError as err:
        parser.error(str(err))
    print(json.dumps(result, ensure_ascii=False, indent=2))
