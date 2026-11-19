# Registers the daily job with Windows Task Scheduler (spec 10.4).
# Run once, from the project folder:   powershell -ExecutionPolicy Bypass -File scripts\install-daily-task.ps1
# Remove it again with:                Unregister-ScheduledTask -TaskName "Football predictor daily"
#
# It runs "uv run fpred daily" every day at 08:00, 12:00 and 18:00, so a morning without internet
# is tried again later the same day (running it again the same day does no harm). If the PC was
# off at one of those times, Windows runs it as soon as the PC is next on. Running this script
# again replaces the task with these times. Output goes to reports\daily-log.txt.

$root = Split-Path -Parent $PSScriptRoot
$uv = (Get-Command uv -ErrorAction Stop).Source
$log = Join-Path $root "reports\daily-log.txt"
$command = "cd /d `"$root`" && `"$uv`" run fpred daily >> `"$log`" 2>&1"
$action = New-ScheduledTaskAction -Execute "cmd.exe" -Argument "/c $command" -WorkingDirectory $root
$triggers = @(
    (New-ScheduledTaskTrigger -Daily -At 8:00am),
    (New-ScheduledTaskTrigger -Daily -At 12:00pm),
    (New-ScheduledTaskTrigger -Daily -At 6:00pm)
)
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
Register-ScheduledTask -TaskName "Football predictor daily" -Action $action -Trigger $triggers `
    -Settings $settings -Description "Refresh football results and freeze predictions" -Force | Out-Null
Write-Host "Done. 'Football predictor daily' will run every day at 08:00, 12:00 and 18:00."
Write-Host "Try it now with: uv run fpred daily"
