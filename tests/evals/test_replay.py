"""`--replay` reaches a separate assistant process, which plays the recording back and calls no model."""

import json
import sys
from pathlib import Path

from core.llm.recording import Recorder
from evals import run
from tests.llm.fakes import CALL, PROMPTS, ROLES, Reading, Setup, ok

ROOT = Path(__file__).resolve().parents[2]
ASSISTANT = """
import json, sys
from pathlib import Path
from core.llm.recording import Replay
from tests.llm.fakes import CALL, PROMPTS, ROLES, Reading
url, folder, recording, *_ = sys.argv[1:]
reply = Replay(Path(recording), url, ROLES, PROMPTS).ask(CALL, Reading)
Path(folder, "replayed.json").write_text(reply.model_dump_json())
Path(folder, "submissions.json").write_text("[]")
"""


def test_main_with_a_recording_gives_the_assistant_the_recorded_reply(tmp_path: Path) -> None:
    recording = tmp_path / "replies.jsonl"
    live = Recorder(Setup(ok()).model, recording, ROLES, PROMPTS).ask(CALL, Reading)
    started = f"import sys; sys.path[:0] = [{str(ROOT / 'src')!r}, {str(ROOT)!r}]\n{ASSISTANT}"

    def assistant(url: str, folder: Path, replay: Path | None) -> list[str]:
        return [sys.executable, "-c", started, url, str(folder), str(replay)]

    out = tmp_path / "runs"
    argv = ["--world", "dev", "--task", "WA-D002", "--out", str(out), "--replay", str(recording)]
    run.main(argv, assistant=assistant)

    [replayed] = out.glob("*/replayed.json")
    assert json.loads(replayed.read_text()) == live.model_dump(mode="json")
