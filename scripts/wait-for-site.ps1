# Waits until football-data.co.uk answers, so the daily job does not start before the PC is
# online (at 08:00 it often is not yet: the log showed "getaddrinfo failed" and SSL errors).
# The task from install-daily-task.ps1 runs this first and then the daily job, either way.
#
# Says nothing when the site answers at once; otherwise writes one line for the daily log.
# Exit code 0 when the site answered, 1 when it gave up.
# By hand:   powershell -ExecutionPolicy Bypass -File scripts\wait-for-site.ps1

param(
    [string]$Url = "https://www.football-data.co.uk/fixtures.csv",
    [int]$Tries = 15,          # one try a minute: up to about 19 minutes in all
    [int]$WaitSeconds = 60,
    [int]$TimeoutSec = 20
)

# Windows PowerShell 5.1 may offer only old TLS versions unless told.
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$site = ([Uri]$Url).Host
$started = Get-Date
$firstError = $null
$lastError = $null

function Write-LogLine([string]$level, [string]$message) {
    Write-Output ("{0} {1} wait-for-site: {2}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $level, $message)
}

function Get-MinutesSoFar {
    [math]::Round(((Get-Date) - $started).TotalMinutes, 1)
}

for ($try = 1; $try -le $Tries; $try++) {
    try {
        Invoke-WebRequest -Uri $Url -Method Head -UseBasicParsing -TimeoutSec $TimeoutSec | Out-Null
        if ($firstError) {
            Write-LogLine "INFO" ("{0} answered on try {1}, after {2} minutes (first error: {3})" -f `
                $site, $try, (Get-MinutesSoFar), $firstError)
        }
        exit 0
    } catch {
        $lastError = ($_.Exception.Message -replace "\s+", " ").Trim()
        if (-not $firstError) { $firstError = $lastError }
    }
    if ($try -lt $Tries) { Start-Sleep -Seconds $WaitSeconds }
}

Write-LogLine "WARNING" ("{0} not reachable after {1} tries over {2} minutes (last error: {3}); running the daily job anyway" -f `
    $site, $Tries, (Get-MinutesSoFar), $lastError)
exit 1
