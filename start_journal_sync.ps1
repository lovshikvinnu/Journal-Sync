param(
    [string]$EnvFile = "",
    [switch]$PauseOnExit
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
. (Join-Path $ProjectRoot "scripts\_journal_sync_common.ps1")

$paths = Get-JournalSyncPaths -ProjectRoot $ProjectRoot
$exitCode = 0

try {
    if (-not (Test-Path -LiteralPath $paths.VenvPython -PathType Leaf)) {
        throw "Virtual environment Python not found at $($paths.VenvPython). Run 'python -m venv .venv' and install requirements.txt."
    }
    if (-not (Test-Path -LiteralPath $paths.RunScript -PathType Leaf)) {
        throw "Entrypoint run.py not found at $($paths.RunScript)."
    }

    New-Item -ItemType Directory -Path $paths.LogsDir -Force | Out-Null
    New-Item -ItemType Directory -Path $paths.RuntimeDir -Force | Out-Null

    $status = Resolve-StopTargetPids -Paths $paths
    if ($status.Running) {
        $existingUrl = if ($status.Meta -and $status.Meta.lan_url) { $status.Meta.lan_url } elseif ($status.Meta -and $status.Meta.local_url) { $status.Meta.local_url } else { "active process" }
        Write-Host "Journal Sync is already running (PID: $($status.WorkerPid), URL: $existingUrl)." -ForegroundColor Yellow
        if ($PauseOnExit) {
            Read-Host "Press Enter to close" | Out-Null
        }
        exit 0
    }
    if ($status.StalePid) {
        Remove-Item -LiteralPath $paths.PidFile -Force -ErrorAction SilentlyContinue
    }

    $envToLoad = if (-not [string]::IsNullOrWhiteSpace($EnvFile)) { $EnvFile } else { $paths.EnvFile }
    if ($envToLoad -ne "none") {
        Import-JournalSyncEnvFile -EnvFilePath $envToLoad
    }

    if ([string]::IsNullOrWhiteSpace($env:JOURNAL_SYNC_HOST)) {
        $env:JOURNAL_SYNC_HOST = "0.0.0.0"
    }
    if ([string]::IsNullOrWhiteSpace($env:JOURNAL_SYNC_PORT)) {
        $env:JOURNAL_SYNC_PORT = "5000"
    }
    if ([string]::IsNullOrWhiteSpace($env:JOURNAL_SYNC_SSL_CERT) -and (Test-Path -LiteralPath $paths.DefaultCert -PathType Leaf)) {
        $env:JOURNAL_SYNC_SSL_CERT = $paths.DefaultCert
    }
    if ([string]::IsNullOrWhiteSpace($env:JOURNAL_SYNC_SSL_KEY) -and (Test-Path -LiteralPath $paths.DefaultKey -PathType Leaf)) {
        $env:JOURNAL_SYNC_SSL_KEY = $paths.DefaultKey
    }

    $env:JOURNAL_SYNC_RUNTIME_DIR = $paths.RuntimeDir

    if ([string]::IsNullOrWhiteSpace($env:JOURNAL_SYNC_UPLOAD_TOKEN)) {
        throw "JOURNAL_SYNC_UPLOAD_TOKEN is not configured. Copy .env.example to .env and set a generated upload token before starting."
    }

    $portInt = 0
    if (-not [int]::TryParse($env:JOURNAL_SYNC_PORT, [ref]$portInt) -or $portInt -lt 1 -or $portInt -gt 65535) {
        throw "Invalid JOURNAL_SYNC_PORT '$($env:JOURNAL_SYNC_PORT)'. Must be between 1 and 65535."
    }

    $hasCert = -not [string]::IsNullOrWhiteSpace($env:JOURNAL_SYNC_SSL_CERT)
    $hasKey = -not [string]::IsNullOrWhiteSpace($env:JOURNAL_SYNC_SSL_KEY)
    if ($hasCert -xor $hasKey) {
        throw "Both JOURNAL_SYNC_SSL_CERT and JOURNAL_SYNC_SSL_KEY must be set together."
    }

    $scheme = "http"
    if ($hasCert -and $hasKey) {
        if (-not (Test-Path -LiteralPath $env:JOURNAL_SYNC_SSL_CERT -PathType Leaf)) {
            throw "TLS certificate not found at '$($env:JOURNAL_SYNC_SSL_CERT)'. Generate certificates with: .\.venv\Scripts\python.exe -m backend.certs"
        }
        if (-not (Test-Path -LiteralPath $env:JOURNAL_SYNC_SSL_KEY -PathType Leaf)) {
            throw "TLS private key not found at '$($env:JOURNAL_SYNC_SSL_KEY)'. Generate certificates with: .\.venv\Scripts\python.exe -m backend.certs"
        }
        $scheme = "https"
    } elseif ($env:JOURNAL_SYNC_HOST -notin @("127.0.0.1", "::1", "localhost")) {
        throw "HTTPS certificate and key are required when binding to '$($env:JOURNAL_SYNC_HOST)'. Run: .\.venv\Scripts\python.exe -m backend.certs"
    }

    if (-not [string]::IsNullOrWhiteSpace($env:JOURNAL_SYNC_ARCHIVE_DIR)) {
        if (-not (Test-Path -LiteralPath $env:JOURNAL_SYNC_ARCHIVE_DIR -PathType Container)) {
            throw "Configured archive directory does not exist: '$($env:JOURNAL_SYNC_ARCHIVE_DIR)'."
        }
    }

    # Clean up any leftover stop files for safety.
    Get-ChildItem -LiteralPath $paths.RuntimeDir -Filter "journal_sync_*.stop" -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue

    $stdoutLog = Join-Path $paths.LogsDir "journal_sync_stdout.log"
    $stderrLog = Join-Path $paths.LogsDir "journal_sync_stderr.log"

    $stamp = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")
    Add-Content -LiteralPath $stdoutLog -Value "`n--- Journal Sync startup at $stamp ---" -Encoding UTF8
    Add-Content -LiteralPath $stderrLog -Value "`n--- Journal Sync startup at $stamp ---" -Encoding UTF8

    $proc = Start-Process `
        -FilePath $paths.VenvPython `
        -ArgumentList @("-u", """$($paths.RunScript)""") `
        -WorkingDirectory $paths.ProjectRoot `
        -WindowStyle Hidden `
        -RedirectStandardOutput $stdoutLog `
        -RedirectStandardError $stderrLog `
        -PassThru

    $caCert = if ($scheme -eq "https" -and (Test-Path -LiteralPath $paths.DefaultCa -PathType Leaf)) { $paths.DefaultCa } else { "" }

    $healthResult = $null
    $deadline = (Get-Date).AddSeconds(12)
    while ((Get-Date) -lt $deadline) {
        if ($proc.HasExited) {
            break
        }
        $healthResult = Invoke-JournalSyncHealthCheck -Paths $paths -Scheme $scheme -Port $portInt -CaCertPath $caCert
        if ($null -ne $healthResult -and $healthResult.status_code -eq 200) {
            break
        }
        Start-Sleep -Milliseconds 300
    }

    if ($null -eq $healthResult -or $healthResult.status_code -ne 200) {
        $errTail = ""
        if (Test-Path -LiteralPath $stderrLog -PathType Leaf) {
            $errTail = (Get-Content -LiteralPath $stderrLog -Tail 15 -ErrorAction SilentlyContinue) -join "`n"
        }
        if (-not $proc.HasExited) {
            Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        }
        throw "Journal Sync failed health verification on ${scheme}://127.0.0.1:${portInt}/api/health.`n$errTail"
    }

    # Resolve the actual Python worker PID (child of venv shim if spawned).
    $matchingProcs = Find-JournalSyncProcesses -Paths $paths
    $childWorker = $matchingProcs | Where-Object { [int]$_.ParentProcessId -eq $proc.Id } | Select-Object -First 1
    $workerPid = if ($null -ne $childWorker) { [int]$childWorker.ProcessId } else { [int]$proc.Id }

    $lanIp = Get-DetectedLanIPv4 -Paths $paths
    $localUrl = "${scheme}://127.0.0.1:${portInt}"
    $lanUrl = if ($env:JOURNAL_SYNC_HOST -eq "0.0.0.0" -and $lanIp) { "${scheme}://${lanIp}:${portInt}" } elseif ($env:JOURNAL_SYNC_HOST -notin @("127.0.0.1", "::1", "localhost", "0.0.0.0")) { "${scheme}://$($env:JOURNAL_SYNC_HOST):${portInt}" } else { $null }

    $pidMetadata = [ordered]@{
        worker_pid   = $workerPid
        launcher_pid = [int]$proc.Id
        host         = $env:JOURNAL_SYNC_HOST
        port         = $portInt
        scheme       = $scheme
        lan_ip       = $lanIp
        local_url    = $localUrl
        lan_url      = $lanUrl
        started_at   = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
        stdout_log   = $stdoutLog
        stderr_log   = $stderrLog
    }
    ($pidMetadata | ConvertTo-Json -Depth 4) | Set-Content -LiteralPath $paths.PidFile -Encoding UTF8

    Write-Host "Journal Sync is running." -ForegroundColor Green
    Write-Host "  PID:       $workerPid"
    Write-Host "  Local URL: $localUrl"
    if ($lanUrl) {
        Write-Host "  LAN URL:   $lanUrl" -ForegroundColor Cyan
    }
    Write-Host "  Health:    $($healthResult.body.application) v$($healthResult.body.version) ($($healthResult.body.status))"
    Write-Host "  Logs:      $($paths.LogsDir)"
} catch {
    Write-Host "Error starting Journal Sync: $($_.Exception.Message)" -ForegroundColor Red
    $exitCode = 1
}

if ($PauseOnExit) {
    Read-Host "Press Enter to close" | Out-Null
}
exit $exitCode
