# Shared helpers for Journal Sync Windows server management scripts.

function Get-JournalSyncPaths {
    param(
        [Parameter(Mandatory = $true)]
        [string]$ProjectRoot
    )

    $resolvedRoot = (Resolve-Path -LiteralPath $ProjectRoot).Path
    $logsDir = if (-not [string]::IsNullOrWhiteSpace($env:JOURNAL_SYNC_LOGS_DIR)) { $env:JOURNAL_SYNC_LOGS_DIR } else { Join-Path $resolvedRoot "logs" }
    $runtimeDir = if (-not [string]::IsNullOrWhiteSpace($env:JOURNAL_SYNC_RUNTIME_DIR)) { $env:JOURNAL_SYNC_RUNTIME_DIR } else { Join-Path $resolvedRoot "runtime" }
    $caFile = if (-not [string]::IsNullOrWhiteSpace($env:JOURNAL_SYNC_SSL_CA)) { $env:JOURNAL_SYNC_SSL_CA } else { Join-Path $resolvedRoot "certs\journal-sync-ca.crt" }
    return [pscustomobject]@{
        ProjectRoot        = $resolvedRoot
        VenvPython         = Join-Path $resolvedRoot ".venv\Scripts\python.exe"
        VenvPythonw        = Join-Path $resolvedRoot ".venv\Scripts\pythonw.exe"
        RunScript          = Join-Path $resolvedRoot "run.py"
        ControlPanelScript = Join-Path $resolvedRoot "journal_sync_panel.py"
        EnvFile            = Join-Path $resolvedRoot ".env"
        LogsDir            = $logsDir
        RuntimeDir         = $runtimeDir
        PidFile            = Join-Path $runtimeDir "journal_sync.pid"
        CertsDir           = Join-Path $resolvedRoot "certs"
        DefaultCert        = Join-Path $resolvedRoot "certs\server.crt"
        DefaultKey         = Join-Path $resolvedRoot "certs\server.key"
        DefaultCa          = $caFile
        IconFile           = Join-Path $resolvedRoot "frontend\assets\journal-sync.ico"
    }
}

function Import-JournalSyncEnvFile {
    param(
        [string]$EnvFilePath,
        [string[]]$ExcludeKeys = @()
    )

    if ([string]::IsNullOrWhiteSpace($EnvFilePath) -or -not (Test-Path -LiteralPath $EnvFilePath -PathType Leaf)) {
        return
    }

    foreach ($rawLine in Get-Content -LiteralPath $EnvFilePath -Encoding UTF8) {
        $line = $rawLine.Trim()
        if ([string]::IsNullOrWhiteSpace($line) -or $line.StartsWith("#")) {
            continue
        }

        $eqIndex = $line.IndexOf("=")
        if ($eqIndex -lt 1) {
            continue
        }

        $key = $line.Substring(0, $eqIndex).Trim()
        if ($ExcludeKeys -contains $key) {
            continue
        }
        $val = $line.Substring($eqIndex + 1).Trim()

        if (($val.StartsWith('"') -and $val.EndsWith('"')) -or ($val.StartsWith("'") -and $val.EndsWith("'"))) {
            if ($val.Length -ge 2) {
                $val = $val.Substring(1, $val.Length - 2)
            }
        }

        $existing = [System.Environment]::GetEnvironmentVariable($key, "Process")
        if ([string]::IsNullOrEmpty($existing)) {
            [System.Environment]::SetEnvironmentVariable($key, $val, "Process")
        }
    }
}

function Test-IsJournalSyncProcess {
    param(
        [Parameter(Mandatory = $true)]
        [int]$ProcessId,
        [Parameter(Mandatory = $true)]
        $Paths
    )

    $proc = Get-CimInstance -ClassName Win32_Process -Filter "ProcessId = $ProcessId" -ErrorAction SilentlyContinue
    if ($null -eq $proc -or [string]::IsNullOrWhiteSpace($proc.CommandLine)) {
        return $false
    }

    $cmd = $proc.CommandLine
    $venvNeedle = $Paths.VenvPython.ToLowerInvariant()
    $runNeedle = $Paths.RunScript.ToLowerInvariant()
    $cmdLower = $cmd.ToLowerInvariant()

    if ($cmdLower.Contains($venvNeedle) -and ($cmdLower.Contains($runNeedle) -or $cmdLower.Contains("run.py"))) {
        return $true
    }
    return $false
}

function Find-JournalSyncProcesses {
    param(
        [Parameter(Mandatory = $true)]
        $Paths
    )

    $venvNeedle = $Paths.VenvPython.ToLowerInvariant()
    $runNeedle = $Paths.RunScript.ToLowerInvariant()

    $matches = @()
    $procs = Get-CimInstance -ClassName Win32_Process -Filter "Name LIKE 'python%'" -ErrorAction SilentlyContinue
    foreach ($p in $procs) {
        if ([string]::IsNullOrWhiteSpace($p.CommandLine)) {
            continue
        }
        $cmdLower = $p.CommandLine.ToLowerInvariant()
        if ($cmdLower.Contains($venvNeedle) -and ($cmdLower.Contains($runNeedle) -or $cmdLower.Contains("run.py"))) {
            $matches += $p
        }
    }
    return $matches
}

function Read-JournalSyncPidMetadata {
    param(
        [Parameter(Mandatory = $true)]
        [string]$PidFile
    )

    if (-not (Test-Path -LiteralPath $PidFile -PathType Leaf)) {
        return $null
    }

    try {
        $raw = Get-Content -LiteralPath $PidFile -Raw -Encoding UTF8
        return ($raw | ConvertFrom-Json)
    } catch {
        return $null
    }
}

function Get-DetectedLanIPv4 {
    param(
        [Parameter(Mandatory = $true)]
        $Paths
    )

    if (-not (Test-Path -LiteralPath $Paths.VenvPython -PathType Leaf)) {
        return $null
    }

    try {
        $ip = & $Paths.VenvPython -c "from backend.network import detect_lan_ipv4; print(detect_lan_ipv4() or '')" 2>$null
        if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace($ip)) {
            return $ip.Trim()
        }
    } catch {
        return $null
    }
    return $null
}

function Invoke-JournalSyncHealthCheck {
    param(
        [Parameter(Mandatory = $true)]
        $Paths,
        [Parameter(Mandatory = $true)]
        [string]$Scheme,
        [Parameter(Mandatory = $true)]
        [int]$Port,
        [string]$CaCertPath = ""
    )

    $url = "${Scheme}://127.0.0.1:${Port}/api/health"
    $pyCode = @"
import json, ssl, sys, urllib.error, urllib.request
url = sys.argv[1]
ca = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else None
ctx = ssl.create_default_context(cafile=ca) if url.startswith('https://') and ca else (ssl.create_default_context() if url.startswith('https://') else None)
handlers = [urllib.request.ProxyHandler({})]
if ctx is not None:
    handlers.append(urllib.request.HTTPSHandler(context=ctx))
opener = urllib.request.build_opener(*handlers)
try:
    with opener.open(url, timeout=2.5) as resp:
        body = json.loads(resp.read().decode('utf-8'))
        print(json.dumps({'ok': True, 'status_code': resp.status, 'body': body, 'error': None}))
except urllib.error.HTTPError as exc:
    print(json.dumps({'ok': False, 'status_code': int(exc.code), 'body': None, 'error': f'HTTP {exc.code}'}))
except Exception as exc:
    print(json.dumps({'ok': False, 'status_code': 0, 'body': None, 'error': f'{type(exc).__name__}: {exc}'}))
"@

    $tmpCheck = Join-Path $env:TEMP ("jsync_hc_" + [Guid]::NewGuid().ToString("N") + ".py")
    try {
        Set-Content -LiteralPath $tmpCheck -Value $pyCode -Encoding UTF8
        $output = & $Paths.VenvPython $tmpCheck $url $CaCertPath 2>$null
        if ($LASTEXITCODE -eq 0 -and -not [string]::IsNullOrWhiteSpace($output)) {
            return ($output | ConvertFrom-Json)
        }
    } catch {
        return [pscustomobject]@{
            ok          = $false
            status_code = 0
            body        = $null
            error       = $_.Exception.Message
        }
    } finally {
        Remove-Item -LiteralPath $tmpCheck -Force -ErrorAction SilentlyContinue
    }
    return [pscustomobject]@{
        ok          = $false
        status_code = 0
        body        = $null
        error       = "Health check execution failed"
    }
}

function Resolve-StopTargetPids {
    param(
        [Parameter(Mandatory = $true)]
        $Paths
    )

    $meta = Read-JournalSyncPidMetadata -PidFile $Paths.PidFile
    if ($null -ne $meta -and $meta.worker_pid) {
        $workerPid = [int]$meta.worker_pid
        $procExists = Get-Process -Id $workerPid -ErrorAction SilentlyContinue
        if ($null -eq $procExists) {
            return [pscustomobject]@{
                Running    = $false
                WorkerPid  = $null
                Meta       = $meta
                StalePid   = $true
                ForeignPid = $false
            }
        }
        $isValid = Test-IsJournalSyncProcess -ProcessId $workerPid -Paths $Paths
        if ($isValid) {
            return [pscustomobject]@{
                Running    = $true
                WorkerPid  = $workerPid
                Meta       = $meta
                StalePid   = $false
                ForeignPid = $false
            }
        }
        return [pscustomobject]@{
            Running    = $false
            WorkerPid  = $workerPid
            Meta       = $meta
            StalePid   = $false
            ForeignPid = $true
        }
    }

    $found = Find-JournalSyncProcesses -Paths $Paths
    if ($found.Count -gt 0) {
        # Prefer child worker process over venv shim if multiple processes exist.
        $foundIds = @($found | ForEach-Object { [int]$_.ProcessId })
        $worker = $found | Where-Object { $foundIds -contains [int]$_.ParentProcessId } | Select-Object -First 1
        if ($null -eq $worker) {
            $worker = $found | Select-Object -First 1
        }
        return [pscustomobject]@{
            Running    = $true
            WorkerPid  = [int]$worker.ProcessId
            Meta       = $null
            StalePid   = $false
            ForeignPid = $false
        }
    }

    return [pscustomobject]@{
        Running    = $false
        WorkerPid  = $null
        Meta       = $null
        StalePid   = $false
        ForeignPid = $false
    }
}
