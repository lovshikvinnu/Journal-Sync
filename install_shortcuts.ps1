param(
    [string]$TargetDir = ""
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
. (Join-Path $ProjectRoot "scripts\_journal_sync_common.ps1")

$paths = Get-JournalSyncPaths -ProjectRoot $ProjectRoot
$desktopDir = if (-not [string]::IsNullOrWhiteSpace($TargetDir)) { $TargetDir } else { [Environment]::GetFolderPath("Desktop") }

if (-not (Test-Path -LiteralPath $desktopDir -PathType Container)) {
    throw "Target shortcut directory does not exist: '$desktopDir'"
}
if (-not (Test-Path -LiteralPath $paths.VenvPythonw -PathType Leaf)) {
    throw "Virtual environment GUI launcher not found at $($paths.VenvPythonw). Ensure Python with venv is installed."
}
if (-not (Test-Path -LiteralPath $paths.ControlPanelScript -PathType Leaf)) {
    throw "Control panel script not found at $($paths.ControlPanelScript)."
}

# Remove legacy Phase 5 shortcuts replaced by the unified control panel shortcut.
# Unrelated desktop shortcuts are never touched.
$legacyShortcuts = @(
    "Start Journal Sync.lnk",
    "Stop Journal Sync.lnk",
    "Journal Sync Status.lnk"
)
foreach ($legacyName in $legacyShortcuts) {
    $legacyPath = Join-Path $desktopDir $legacyName
    if (Test-Path -LiteralPath $legacyPath -PathType Leaf) {
        Remove-Item -LiteralPath $legacyPath -Force
        Write-Host "Removed old shortcut: $legacyPath" -ForegroundColor Yellow
    }
}

$iconLocation = if (Test-Path -LiteralPath $paths.IconFile -PathType Leaf) { "$($paths.IconFile),0" } else { "$($paths.VenvPythonw),0" }

$shell = New-Object -ComObject WScript.Shell
$lnkPath = Join-Path $desktopDir "Journal Sync.lnk"
$shortcut = $shell.CreateShortcut($lnkPath)
$shortcut.TargetPath = $paths.VenvPythonw
$shortcut.Arguments = """$($paths.ControlPanelScript)"""
$shortcut.WorkingDirectory = $paths.ProjectRoot
$shortcut.IconLocation = $iconLocation
$shortcut.Description = "Open Journal Sync desktop control panel"
$shortcut.Save()
Write-Host "Created shortcut: $lnkPath" -ForegroundColor Green
