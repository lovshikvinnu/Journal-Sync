param(
    [string]$EnvFile = "",
    [switch]$Json,
    [switch]$PauseOnExit
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
. (Join-Path $ProjectRoot "scripts\_journal_sync_common.ps1")

$paths = Get-JournalSyncPaths -ProjectRoot $ProjectRoot

$envToLoad = if (-not [string]::IsNullOrWhiteSpace($EnvFile)) { $EnvFile } else { $paths.EnvFile }
if ($envToLoad -ne "none") {
    Import-JournalSyncEnvFile -EnvFilePath $envToLoad -ExcludeKeys @("JOURNAL_SYNC_UPLOAD_TOKEN")
}

$target = Resolve-StopTargetPids -Paths $paths
$lanIp = Get-DetectedLanIPv4 -Paths $paths

$meta = $target.Meta
$configuredHost = if (-not [string]::IsNullOrWhiteSpace($env:JOURNAL_SYNC_HOST)) { $env:JOURNAL_SYNC_HOST } else { "0.0.0.0" }
$configuredPort = 5000
if (-not [string]::IsNullOrWhiteSpace($env:JOURNAL_SYNC_PORT)) {
    [void][int]::TryParse($env:JOURNAL_SYNC_PORT, [ref]$configuredPort)
}
$hasConfiguredTls = (
    (-not [string]::IsNullOrWhiteSpace($env:JOURNAL_SYNC_SSL_CERT) -and -not [string]::IsNullOrWhiteSpace($env:JOURNAL_SYNC_SSL_KEY)) -or
    ((Test-Path -LiteralPath $paths.DefaultCert -PathType Leaf) -and (Test-Path -LiteralPath $paths.DefaultKey -PathType Leaf))
)

$hostBind = if ($meta -and $meta.host) { [string]$meta.host } else { $configuredHost }
$scheme = if ($meta -and $meta.scheme) { [string]$meta.scheme } elseif ($hasConfiguredTls) { "https" } else { "http" }
$port = if ($meta -and $meta.port) { [int]$meta.port } else { $configuredPort }
$displayLanIp = if ($lanIp) { $lanIp } elseif ($meta -and $meta.lan_ip) { [string]$meta.lan_ip } else { $null }
$localUrl = "${scheme}://127.0.0.1:${port}"
$lanUrl = if ($hostBind -eq "0.0.0.0" -and $displayLanIp) {
    "${scheme}://${displayLanIp}:${port}"
} elseif ($hostBind -notin @("127.0.0.1", "::1", "localhost", "0.0.0.0")) {
    "${scheme}://${hostBind}:${port}"
} else {
    $null
}

$processState = if ($target.Running) {
    "running"
} elseif ($target.ForeignPid) {
    "foreign_pid"
} elseif ($target.StalePid) {
    "stale_pid"
} else {
    "stopped"
}

$healthOk = $false
$healthStatus = "not_running"
$healthError = $null
$healthBody = $null

if ($target.Running) {
    $caCert = if ($scheme -eq "https" -and (Test-Path -LiteralPath $paths.DefaultCa -PathType Leaf)) { $paths.DefaultCa } else { "" }
    $health = Invoke-JournalSyncHealthCheck -Paths $paths -Scheme $scheme -Port $port -CaCertPath $caCert
    if ($null -ne $health -and $health.status_code -eq 200) {
        $healthOk = $true
        $healthStatus = "ok"
        $healthBody = $health.body
    } else {
        $healthOk = $false
        $healthStatus = "unreachable"
        $healthError = if ($health -and $health.error) { [string]$health.error } else { "Health check failed" }
    }
}

if ($Json) {
    $payload = [ordered]@{
        process_state = $processState
        pid           = if ($target.Running -or $target.ForeignPid) { $target.WorkerPid } else { $null }
        host          = $hostBind
        scheme        = $scheme
        port          = $port
        lan_ip        = $displayLanIp
        lan_url       = $lanUrl
        local_url     = $localUrl
        health_ok     = $healthOk
        health_status = $healthStatus
        health_error  = $healthError
        health_body   = $healthBody
        checked_at    = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
    }
    Write-Output ($payload | ConvertTo-Json -Depth 5 -Compress)
    exit 0
}

Write-Host "=== Journal Sync Status ===" -ForegroundColor Cyan

if (-not $target.Running) {
    if ($target.ForeignPid) {
        Write-Host "  Status:  PID ownership mismatch (PID $($target.WorkerPid) is not Journal Sync)" -ForegroundColor Red
    } elseif ($target.StalePid) {
        Write-Host "  Status:  Stopped (stale PID file detected)" -ForegroundColor Yellow
    } else {
        Write-Host "  Status:  Stopped" -ForegroundColor Yellow
    }
    Write-Host "  Port:    $port ($($scheme.ToUpper()))"
    if ($displayLanIp) {
        Write-Host "  LAN IP:  $displayLanIp"
    }
    if ($PauseOnExit) {
        Read-Host "Press Enter to close" | Out-Null
    }
    exit 0
}

Write-Host "  Status:    Running" -ForegroundColor Green
Write-Host "  PID:       $($target.WorkerPid)"
Write-Host "  Protocol:  $($scheme.ToUpper()) on port $port"
Write-Host "  LAN IP:    $(if ($displayLanIp) { $displayLanIp } else { 'Not detected' })"
Write-Host "  LAN URL:   $(if ($lanUrl) { $lanUrl } else { 'Unavailable' })"
Write-Host "  Local URL: $localUrl"

if ($healthOk -and $null -ne $healthBody) {
    Write-Host "  Health:    OK ($($healthBody.application) v$($healthBody.version), status=$($healthBody.status))" -ForegroundColor Green
} else {
    Write-Host "  Health:    Unreachable on $localUrl/api/health ($healthError)" -ForegroundColor Red
}

if ($PauseOnExit) {
    Read-Host "Press Enter to close" | Out-Null
}
exit 0
