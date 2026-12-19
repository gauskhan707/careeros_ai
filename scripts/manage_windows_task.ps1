# Consent-only, reversible Windows Task Scheduler helper for CareerOS AI.
# Running interactively asks/requires explicit -Consent to register a local logon task.
param(
    [ValidateSet("Status", "Install", "Uninstall")]
    [string]$Action = "Status",
    [switch]$Consent,
    [string]$TaskName = "CareerOS-AI-Local"
)
$ErrorActionPreference = "Stop"
$RepoRoot = (Split-Path -Parent $PSScriptRoot)
$Launcher = Join-Path $RepoRoot "scripts\start_windows.ps1"

if ($Action -eq "Status") {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($null -eq $task) {
        Write-Host "Task '$TaskName' is NOT installed."
    } else {
        Write-Host "Task '$TaskName' state: $($task.State)"
    }
    return
}

if ($Action -eq "Uninstall") {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Uninstalled task '$TaskName'."
    } else {
        Write-Host "Task '$TaskName' was not present."
    }
    return
}

if ($Action -eq "Install") {
    if (-not $Consent) {
        throw "Explicit -Consent switch is required to register a persistent Windows startup task."
    }
    $ActionObj = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$Launcher`" -EnableScheduler" -WorkingDirectory $RepoRoot
    $TriggerObj = New-ScheduledTaskTrigger -AtLogOn
    $PrincipalObj = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $TaskName -Action $ActionObj -Trigger $TriggerObj -Principal $PrincipalObj -Description "CareerOS AI local server + IST scheduler (reversible user task)" -Force | Out-Null
    Write-Host "Installed reversible per-user task '$TaskName'. Run with -Action Uninstall to remove anytime."
}
