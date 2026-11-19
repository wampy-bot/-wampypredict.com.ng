"""The Windows task (scripts/install-daily-task.ps1) runs the daily job three times a day, so a
morning with no internet is retried at noon and in the evening."""

import re
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "install-daily-task.ps1"


def test_the_task_runs_at_eight_noon_and_six() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    times = re.findall(r"New-ScheduledTaskTrigger -Daily -At ([0-9:]+[ap]m)", text)
    assert times == ["8:00am", "12:00pm", "6:00pm"]
    assert "-StartWhenAvailable" in text                  # a missed run happens when the PC is on
    assert 'TaskName "Football predictor daily"' in text and "-Force" in text   # replaces, never adds
