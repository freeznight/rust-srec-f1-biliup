[CmdletBinding()]
param([string]$Python = (Get-Command python.exe -ErrorAction Stop).Source)
$ErrorActionPreference = 'Stop'
$taskName = 'RustSrec-F1-Queue'
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
    throw "Task already exists. Inspect its action before changing anything."
}
$pythonW = Join-Path (Split-Path -LiteralPath $Python) 'pythonw.exe'
if (!(Test-Path -LiteralPath $pythonW)) {throw 'pythonw.exe is required'}
& $Python -X utf8 (Join-Path $PSScriptRoot 'configure.py') validate
if ($LASTEXITCODE -ne 0) {throw 'Check settings.json'}
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$worker = Join-Path $PSScriptRoot 'worker.py'
$action = New-ScheduledTaskAction -Execute $pythonW -Argument ('-X utf8 "' + $worker + '" run') -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -MultipleInstances Queue -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 3)
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Description 'Run the local F1 queue at logon or on a Rust-Srec event'
$actual = Get-ScheduledTask -TaskName $taskName
if ($actual.Settings.ExecutionTimeLimit -ne 'PT0S' -or $actual.Settings.MultipleInstances -ne 'Queue') {
    throw 'Check the saved task settings before activation'
}
Write-Output 'Worker registered. Review the workflow before creating ACTIVE.'
