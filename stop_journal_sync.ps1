param(
    [int]$GracefulTimeoutSeconds = 15,
    [switch]$PauseOnExit
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
. (Join-Path $ProjectRoot "scripts\_journal_sync_common.ps1")

$paths = Get-JournalSyncPaths -ProjectRoot $ProjectRoot
$exitCode = 0

try {
    $target = Resolve-StopTargetPids -Paths $paths
    if (-not $target.Running) {
        if ($target.ForeignPid) {
            Write-Host "Refusing to stop PID $($target.WorkerPid): process does not belong to Journal Sync." -ForegroundColor Red
            $exitCode = 1
        } elseif ($target.StalePid) {
            Remove-Item -LiteralPath $paths.PidFile -Force -ErrorAction SilentlyContinue
            Write-Host "Journal Sync is not running (cleaned up stale PID file)." -ForegroundColor Yellow
        } else {
            Write-Host "Journal Sync is not running." -ForegroundColor Yellow
        }
        if ($PauseOnExit) {
            Read-Host "Press Enter to close" | Out-Null
        }
        exit $exitCode
    }

    $workerPid = $target.WorkerPid
    if (-not (Test-IsJournalSyncProcess -ProcessId $workerPid -Paths $paths)) {
        throw "Refusing to terminate PID ${workerPid}: process ownership check failed."
    }

    New-Item -ItemType Directory -Path $paths.RuntimeDir -Force | Out-Null
    $stopFile = Join-Path $paths.RuntimeDir "journal_sync_${workerPid}.stop"
    Set-Content -LiteralPath $stopFile -Value (Get-Date).ToUniversalTime().ToString("o") -Encoding UTF8

    Write-Host "Requesting graceful shutdown for Journal Sync (PID: $workerPid)..."
    $deadline = (Get-Date).AddSeconds($GracefulTimeoutSeconds)
    $stoppedGracefully = $false

    while ((Get-Date) -lt $deadline) {
        $alive = Get-Process -Id $workerPid -ErrorAction SilentlyContinue
        if ($null -eq $alive) {
            $stoppedGracefully = $true
            break
        }
        Start-Sleep -Milliseconds 250
    }

    if ($stoppedGracefully) {
        Write-Host "Journal Sync stopped gracefully (PID: $workerPid)." -ForegroundColor Green
    } else {
        Write-Host "Graceful shutdown timed out after ${GracefulTimeoutSeconds}s; forcing termination of PID $workerPid..." -ForegroundColor Yellow
        if (Test-IsJournalSyncProcess -ProcessId $workerPid -Paths $paths) {
            Stop-Process -Id $workerPid -Force -ErrorAction SilentlyContinue
            Start-Sleep -Milliseconds 300
        }
        if ($target.Meta -and $target.Meta.launcher_pid) {
            $launcherPid = [int]$target.Meta.launcher_pid
            if ($launcherPid -ne $workerPid -and (Test-IsJournalSyncProcess -ProcessId $launcherPid -Paths $paths)) {
                Stop-Process -Id $launcherPid -Force -ErrorAction SilentlyContinue
            }
        }
        Write-Host "Journal Sync stopped (forced after graceful timeout)." -ForegroundColor Yellow
    }

    Remove-Item -LiteralPath $stopFile -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $paths.PidFile -Force -ErrorAction SilentlyContinue
} catch {
    Write-Host "Error stopping Journal Sync: $($_.Exception.Message)" -ForegroundColor Red
    $exitCode = 1
}

if ($PauseOnExit) {
    Read-Host "Press Enter to close" | Out-Null
}
exit $exitCode
