"""Run by test_lease.py in a process of its own.

usage: lease_child.py <state folder> <mode>

  work  takes the lease, says "held", and works its processor and the disk until it is killed
  try   says "held" or "busy", and ends
"""

import json
import os
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parents[2] / "src")]

from assistant.lease import Busy, held  # noqa: E402  (the path above is needed first)


def main(folder: Path, mode: str) -> None:
    try:
        with held(folder, f"run-{os.getpid()}") as journal:
            print("held", flush=True)
            while mode == "work":
                json.loads(json.dumps(list(range(200_000))))
                journal.start_task(f"T-{os.getpid()}")
    except Busy:
        print("busy", flush=True)


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])
