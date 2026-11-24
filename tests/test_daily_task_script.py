"""The Windows task (scripts/install-daily-task.ps1) runs the daily job three times a day, so a
morning with no internet is retried at noon and in the evening. Each run first waits for
football-data.co.uk to answer (scripts/wait-for-site.ps1), because at 08:00 the PC is often not
online yet, and then runs the job whether or not the site answered."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "install-daily-task.ps1"
WAIT = SCRIPT.parent / "wait-for-site.ps1"
POWERSHELL = shutil.which("powershell.exe")


def _wait(*args: str) -> subprocess.CompletedProcess[str]:
    assert POWERSHELL is not None
    return subprocess.run(
        [POWERSHELL, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(WAIT), *args],
        capture_output=True, text=True, timeout=120,
    )


def _default(name: str) -> int:
    match = re.search(rf"\[int\]\${name}\s*=\s*(\d+)", WAIT.read_text(encoding="utf-8"))
    assert match, f"wait-for-site.ps1 has no default for ${name}"
    return int(match.group(1))


def test_the_task_runs_at_eight_noon_and_six() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    times = re.findall(r"New-ScheduledTaskTrigger -Daily -At ([0-9:]+[ap]m)", text)
    assert times == ["8:00am", "12:00pm", "6:00pm"]
    assert "-StartWhenAvailable" in text                  # a missed run happens when the PC is on
    assert 'TaskName "Football predictor daily"' in text and "-Force" in text   # replaces, never adds


def test_the_task_waits_for_the_site_then_runs_the_job_anyway() -> None:
    command = re.search(r'\$command = "(.*)"', SCRIPT.read_text(encoding="utf-8"))
    assert command, "install-daily-task.ps1 has no $command line"
    command = command.group(1)
    wait_at, job_at = command.find("wait-for-site.ps1"), command.find("fpred daily")
    assert 0 <= wait_at < job_at                           # the wait comes first
    between = command[wait_at:job_at]
    assert " & " in between and "&&" not in between        # the job runs even if the wait gave up


def test_the_task_runs_without_a_window_anyone_could_close() -> None:
    # A visible console window can be closed or hit by a stray Ctrl+C. That stopped the runs of
    # 2026-11-20 18:00 and 2026-11-21 08:00 (task result 0xC000013A, a lone "^C" in the log)
    # while the wait for the site kept the window open.
    action = re.search(r'New-ScheduledTaskAction -Execute "([^"]+)" -Argument "([^"]*)"',
                       SCRIPT.read_text(encoding="utf-8"))
    assert action, "install-daily-task.ps1 has no New-ScheduledTaskAction line"
    assert action.group(1) == "conhost.exe"
    assert action.group(2) == "--headless cmd.exe /c $command"


def test_the_longest_wait_leaves_the_job_thirty_minutes() -> None:
    # The job itself can take about 25 minutes when every download needs all its tries
    # (13 files, each up to 3 tries of 30 seconds with 10-second pauses; see sources/http.py).
    tries, wait_seconds, timeout = _default("Tries"), _default("WaitSeconds"), _default("TimeoutSec")
    longest = tries * timeout + (tries - 1) * wait_seconds
    limit = re.search(r"-ExecutionTimeLimit \(New-TimeSpan -Minutes (\d+)\)",
                      SCRIPT.read_text(encoding="utf-8"))
    assert limit, "the task has no time limit in minutes"
    assert longest + 30 * 60 <= int(limit.group(1)) * 60
    assert longest >= 10 * 60                              # long enough for a PC still waking up


@pytest.mark.skipif(POWERSHELL is None, reason="needs Windows PowerShell")
def test_the_wait_gives_up_after_its_tries_and_says_so() -> None:
    done = _wait("-Url", "https://127.0.0.1:9/", "-Tries", "2", "-WaitSeconds", "0",
                 "-TimeoutSec", "5")
    assert done.returncode == 1
    assert "not reachable after 2 tries" in done.stdout
    assert "running the daily job anyway" in done.stdout


@pytest.mark.network
@pytest.mark.skipif(POWERSHELL is None, reason="needs Windows PowerShell")
def test_the_wait_is_silent_when_the_site_answers_at_once() -> None:
    done = _wait("-Tries", "1")
    assert done.returncode == 0
    assert done.stdout.strip() == ""                       # the log only hears about bad mornings
