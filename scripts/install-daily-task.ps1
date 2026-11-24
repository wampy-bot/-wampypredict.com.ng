# Registers the daily job with Windows Task Scheduler (spec 10.4).
# Run once, from the project folder:   powershell -ExecutionPolicy Bypass -File scripts\install-daily-task.ps1
# Remove it again with:                Unregister-ScheduledTask -TaskName "Football predictor daily"
#
# It runs "uv run fpred daily" every day at 08:00, 12:00 and 18:00, so a morning without internet
# is tried again later the same day (running it again the same day does no harm). If the PC was
# off at one of those times, Windows runs it as soon as the PC is next on. Running this script
# again replaces the task with these times. Output goes to reports\daily-log.txt.
#
# Each run first waits up to about 19 minutes for football-data.co.uk to answer
# (scripts\wait-for-site.ps1), because at 08:00 the PC is often not online yet. The daily job
# runs after the wait whether or not the site answered ("&", not "&&"), so a bad morning is
# still logged and the stored data is still frozen.
#
# The run has no window ("conhost.exe --headless"). A visible window could be closed, or get a
# stray Ctrl+C, while the wait kept it open: that stopped the runs of 2026-11-20 18:00 and
# 2026-11-21 08:00 (task result 0xC000013A). The cost: Task Scheduler's "Last Run Result" is now
# always 0x0, so check reports\daily-log.txt instead (every good run ends with "Report card").

$root = Split-Path -Parent $PSScriptRoot
$uv = (Get-Command uv -ErrorAction Stop).Source
$log = Join-Path $root "reports\daily-log.txt"
$command = "cd /d `"$root`" && (powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\wait-for-site.ps1 >> `"$log`" 2>&1 & `"$uv`" run fpred daily >> `"$log`" 2>&1)"
$action = New-ScheduledTaskAction -Execute "conhost.exe" -Argument "--headless cmd.exe /c $command" -WorkingDirectory $root
$triggers = @(
    (New-ScheduledTaskTrigger -Daily -At 8:00am),
    (New-ScheduledTaskTrigger -Daily -At 12:00pm),
    (New-ScheduledTaskTrigger -Daily -At 6:00pm)
)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 60)
Register-ScheduledTask -TaskName "Football predictor daily" -Action $action -Trigger $triggers `
    -Settings $settings -Description "Refresh football results and freeze predictions" -Force | Out-Null
Write-Host "Done. 'Football predictor daily' will run every day at 08:00, 12:00 and 18:00,"
Write-Host "each time waiting up to about 19 minutes for football-data.co.uk first."
Write-Host "Try it now with: uv run fpred daily"
