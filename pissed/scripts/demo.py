"""Reproducible offline simulation. No account, model calls or GitHub access."""

import tempfile
from pathlib import Path
from control import connect, handle


def demo():
    with tempfile.TemporaryDirectory() as directory:
        db = connect(Path(directory) / "demo.sqlite")
        try:
            print("minutes     used    target chats    reason")
            for minute, used, ok in [
                (0, 20, True),
                (5, 21, True),
                (10, 22, True),
                (15, 23, True),
                (20, 35, True),
                (25, 37, False),
                (120, 38, True),
            ]:
                at = 1000 + minute * 60
                data = dict(
                    n=2,
                    maxN=6,
                    mode="fixed",
                    at=at,
                    until=8200,
                    reset=8200,
                    used=used,
                    period="demo",
                    allowed=True,
                    reserve=10,
                    ready=12,
                    qualityOK=ok,
                )
                with db:
                    result = handle(db, "plan", "demo", data, at)
                print(
                    f"{minute:>7}   {used:>5}%    {result['parallel']:>12}    {result.get('reason', result['work'])}"
                )
        finally:
            db.close()


if __name__ == "__main__":
    demo()
