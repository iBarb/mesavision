# Arranque automatico de MesaVision al encender la PC.
# - Publica el panel en https://desktop-62rmj9e.tail1118ea.ts.net/ (tailscale serve -> 127.0.0.1:8000)
# - Lanza servidor.py y lo reinicia si se cae.
# Lo ejecuta la tarea programada "MesaVision" (ver instalar_arranque.ps1).

$ErrorActionPreference = "Continue"
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $dir

$python    = Join-Path $dir ".venv\Scripts\python.exe"
$tailscale = "C:\Program Files\Tailscale\tailscale.exe"
$logDir    = Join-Path $dir "data\logs"
New-Item -ItemType Directory -Force $logDir | Out-Null
$log = Join-Path $logDir "arranque.log"

$argumentos = @(
    "servidor.py",
    "--fuente", "https://www.youtube.com/watch?v=9P2yrNh0oJ4",
    "--recorte", "0,180,1280,540",
    "--mesas", "mesas_eldorado.json",
    "--sin-demo",
    "--tamano-imagen", "1280",
    "--confianza", "0.35"
)

function Write-Log($msg) {
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  $msg" | Out-File -Append -Encoding utf8 $log
}

Write-Log "=== Inicio ==="

# 1) Publicar por Tailscale en segundo plano: reintenta cada 30 s hasta que Tailscale este conectado
#    (la config de serve queda guardada en Tailscale, asi que basta con lograrlo una vez)
Start-Job -ArgumentList $tailscale, $log -ScriptBlock {
    param($tailscale, $log)
    $avisado = $false
    while ($true) {
        $salida = (& $tailscale serve --bg 8000 2>&1 | Out-String).Trim()
        if ($LASTEXITCODE -eq 0) {
            "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  tailscale serve OK" | Out-File -Append -Encoding utf8 $log
            break
        }
        if (-not $avisado) {
            "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')  tailscale aun no listo ($salida); reintentando cada 30 s" |
                Out-File -Append -Encoding utf8 $log
            $avisado = $true
        }
        Start-Sleep -Seconds 30
    }
} | Out-Null

# 2) Servidor con reinicio automatico
while ($true) {
    Write-Log "Iniciando servidor.py"
    $p = Start-Process -FilePath $python -ArgumentList $argumentos -WorkingDirectory $dir `
        -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $logDir "servidor.out.log") `
        -RedirectStandardError  (Join-Path $logDir "servidor.err.log")
    $p.WaitForExit()
    Write-Log "servidor.py termino (codigo $($p.ExitCode)); reinicio en 15 s"
    Start-Sleep -Seconds 15
}
