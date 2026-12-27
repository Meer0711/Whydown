"""Copies the recordings into the app, with the true cause of each: python pack.py <recordings folder>"""

import json
import shutil
import sys
from pathlib import Path

SAMPLES = Path(__file__).parent.parent / "backend/whydown/samples"
NAME = "Fernhollow Market"
# story: title, true causes, already over, shown in the app, what to load after the fix
KEY = {
    "leaky-release": ("Orders fail and the shelf is empty", [("stock", "bad_release")], False, True, "after-the-fix"),
    "just-recovered": ("Trouble that ended before anyone looked", [("stock", "bad_release")], True, True, None),
    "after-the-fix": ("After the fix", [], False, False, None),
    "bad-release": ("Half of the shelf pages break", [("catalog", "bad_release")], False, False, "healthy"),
    "memory-leak": ("The basket stops working", [("basket", "memory_full")], False, True, "healthy"),
    "slow-courier": ("Checkout is slow and then fails", [("parcel-courier", "partner_outage")], False, False, "healthy"),
    "crash": ("Nobody can pay", [("payments", "went_silent")], False, True, "healthy"),
    "stuck-emails": ("No order emails arrive", [("email-queue", "queue_stuck")], False, False, "healthy"),
    "two-problems": ("Search and checkout break together", [("search", "bad_config"), ("parcel-courier", "partner_outage")], False, True, "healthy"),
    "rush": ("Far too many visitors", [("gateway", "traffic_surge")], False, False, "healthy"),
    "busy-day": ("A busy sale day, but nothing is wrong", [], False, True, None),
    "healthy": ("A normal day", [], False, False, None),
}


def main(recordings: Path) -> None:
    index = []
    for story, (title, causes, over, show, after) in KEY.items():
        if not (recordings / story).is_dir():
            print("missing:", story)
            continue
        target = SAMPLES / f"fernhollow-{story}"
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(recordings / story, target)
        index.append(
            {
                "id": f"fernhollow-{story}", "company": NAME, "title": title, "over": over, "show": show,
                "causes": [{"service": s, "cause": c} for s, c in causes], "next": f"fernhollow-{after}" if after else None,
            }
        )  # fmt: skip
    (SAMPLES / "recorded.json").write_text(json.dumps(index, indent=2) + "\n")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
