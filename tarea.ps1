# Tarea diaria: actualiza la cartelera, la sube a GitHub y avisa si hay obras nuevas.
# La lanza el Programador de tareas de Windows (tarea "Cartelera Cordoba").
# Solo ASCII en este fichero: Windows PowerShell 5.1 lee mal los acentos sin BOM.

param([switch]$PruebaAviso)

$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$web = 'https://mgmorente.github.io/cartelera-cordoba/'
$log = Join-Path $dir 'datos\registro.log'

function Show-Aviso([string]$titulo, [string]$texto) {
    try {
        [void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
        [void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]
        $t = [System.Security.SecurityElement]::Escape($titulo)
        $x = [System.Security.SecurityElement]::Escape($texto)
        $xml = New-Object Windows.Data.Xml.Dom.XmlDocument
        $xml.LoadXml("<toast activationType='protocol' launch='$web' scenario='reminder'><visual><binding template='ToastGeneric'><text>$t</text><text>$x</text></binding></visual><actions><action content='Abrir cartelera' activationType='protocol' arguments='$web'/><action content='Cerrar' activationType='system' arguments='dismiss'/></actions></toast>")
        $app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
        [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
    } catch {
        Add-Content -Path $log -Value ("No se pudo mostrar el aviso: " + $_.Exception.Message) -Encoding utf8
    }
}

# Correo opcional: si existe datos\correo.txt con una direccion, el aviso se envia
# tambien por email desde el Outlook de escritorio de este PC (sin guardar claves).
function Send-Correo([string]$asunto, [string]$cuerpo) {
    $fichero = Join-Path $dir 'datos\correo.txt'
    if (-not (Test-Path $fichero)) { return }
    $para = (Get-Content $fichero -TotalCount 1).Trim()
    if (-not $para) { return }
    try {
        $outlook = New-Object -ComObject Outlook.Application
        $m = $outlook.CreateItem(0)
        $m.To = $para
        $m.Subject = $asunto
        $m.Body = $cuerpo + "`r`n`r`n" + $web
        $m.Send()
        Add-Content -Path $log -Value "Correo enviado." -Encoding utf8
    } catch {
        Add-Content -Path $log -Value ("No se pudo enviar el correo: " + $_.Exception.Message) -Encoding utf8
    }
}

if ($PruebaAviso) {
    Show-Aviso 'Cartelera Cordoba: prueba' 'Asi se vera el aviso cuando salga una obra nueva.'
    Send-Correo 'Cartelera Cordoba: prueba' 'Asi llegara el aviso cuando salga una obra nueva.'
    exit 0
}

[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = 'utf-8'
$python = (Get-Command python -ErrorAction SilentlyContinue).Source
if (-not $python) { $python = (Get-Command py -ErrorAction SilentlyContinue).Source }
if (-not $python) {
    Show-Aviso 'Cartelera Cordoba: error' 'No encuentro Python para actualizar la cartelera.'
    exit 1
}

$salida = (& $python -I (Join-Path $dir 'actualizar.py') --publicar 2>&1 | Out-String).Trim()
$codigo = $LASTEXITCODE
Add-Content -Path $log -Value ("==== " + (Get-Date -Format 'yyyy-MM-dd HH:mm') + " (salida $codigo)`r`n" + $salida) -Encoding utf8

if ($codigo -ne 0) {
    $ultima = ($salida -split "`n" | Select-Object -Last 1).Trim()
    Show-Aviso 'Cartelera Cordoba: no se pudo actualizar' $ultima
    exit $codigo
}

if ($salida -match 'NUEVAS: (\d+)' -and [int]$Matches[1] -gt 0) {
    $n = [int]$Matches[1]
    $titulos = ($salida -split "`n" | Where-Object { $_ -match '^\s+\+ ' } | ForEach-Object { ($_ -replace '^\s+\+ ', '').Trim() }) -join '; '
    if ($n -eq 1) { $cab = 'Cartelera Cordoba: 1 obra nueva' } else { $cab = "Cartelera Cordoba: $n obras nuevas" }
    Show-Aviso $cab $titulos
    Send-Correo $cab (($titulos -split '; ') -join "`r`n")
}
exit 0
