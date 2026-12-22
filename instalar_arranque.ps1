# Registra la tarea programada "MesaVision" que corre arranque_automatico.ps1 al encender la PC.
# Ejecutar UNA vez en PowerShell como Administrador:
#   powershell -ExecutionPolicy Bypass -File instalar_arranque.ps1
# Para quitarla:  Unregister-ScheduledTask -TaskName MesaVision -Confirm:$false

$dir    = Split-Path -Parent $MyInvocation.MyCommand.Path
$script = Join-Path $dir "arranque_automatico.ps1"

$accion = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`"" `
    -WorkingDirectory $dir
$disparador = New-ScheduledTaskTrigger -AtStartup
$disparador.Delay = "PT30S"   # dar tiempo a la red
# S4U: corre al encender aunque nadie inicie sesion, sin guardar contrasena
$usuario = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType S4U -RunLevel Limited
$ajustes = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
    -StartWhenAvailable -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName "MesaVision" -Action $accion -Trigger $disparador `
    -Principal $usuario -Settings $ajustes -Force -ErrorAction Stop | Out-Null
Write-Host "Tarea 'MesaVision' registrada: se ejecutara al encender la PC."
