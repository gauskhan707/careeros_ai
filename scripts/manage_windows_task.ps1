# Consent-only, reversible Windows Task Scheduler helper for CareerOS AI.
# Running interactively asks/requires explicit -Consent to register a local logon task.
param(
    [ValidateSet("Status", "Install", "Start", "Stop", "Uninstall")]
    [string]$Action = "Status",
    [switch]$Consent,
    [string]$TaskName = "CareerOS-AI-Local"
)
$ErrorActionPreference = "Stop"
$RepoRoot = (Split-Path -Parent $PSScriptRoot)
$Launcher = Join-Path $RepoRoot "scripts\windows_background.py"
$Python = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$Windowless = Join-Path $RepoRoot ".venv\Scripts\pythonw.exe"
$User = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$Arguments = '-B "' + $Launcher + '"'
$task = Get-ScheduledTask -TaskPath '\' -ErrorAction Stop | Where-Object TaskName -EQ $TaskName
if ($task -and ($task.Actions.Count -ne 1 -or $task.Actions[0].Execute -ne $Windowless -or
        $task.Actions[0].Arguments -ne $Arguments)) {
    throw "Another task already uses this name. Its settings have been preserved."
}

if ($Action -eq "Status") {
    if ($null -eq $task) {
        Write-Host "Task '$TaskName' is NOT installed."
    } else {
        Write-Host "Task '$TaskName' state: $($task.State)"
    }
    return
}

if ($Action -eq "Start" -or $Action -eq "Stop") {
    if (-not $task) { throw "Install the startup task first." }
    if ($Action -eq "Start") { Start-ScheduledTask -InputObject $task }
    else { Stop-ScheduledTask -InputObject $task }
    return
}

if ($Action -eq "Uninstall") {
    if ($task) {
        if ($task.State -eq 'Running') { Stop-ScheduledTask -InputObject $task }
        Unregister-ScheduledTask -InputObject $task -Confirm:$false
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
    if ($task) { throw "Already installed. Use -Action Start to start the existing task." }
    if (-not (Test-Path -LiteralPath $Windowless)) { throw "Run the normal launcher first." }
    $ActionObj = New-ScheduledTaskAction -Execute $Windowless -Argument $Arguments -WorkingDirectory $RepoRoot
    $TriggerObj = New-ScheduledTaskTrigger -AtLogOn -User $User
    $PrincipalObj = New-ScheduledTaskPrincipal -UserId $User -LogonType Interactive -RunLevel Limited
    $Settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 5)
    $created = Register-ScheduledTask -TaskName $TaskName -Action $ActionObj -Trigger $TriggerObj -Principal $PrincipalObj -Settings $Settings -Description "CareerOS AI local server + IST scheduler (reversible user task)"
    try {
        & $Python -B $Launcher --enable
        if ($LASTEXITCODE -ne 0) { throw "CareerOS configuration failed." }
    } catch {
        Unregister-ScheduledTask -InputObject $created -Confirm:$false
        throw
    }
    Write-Host "Installed reversible per-user task '$TaskName'. Run with -Action Uninstall to remove anytime."
}
