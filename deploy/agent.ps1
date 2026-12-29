# This supervisor owns only the ngrok process it starts.
$ErrorActionPreference = 'Stop'
$folder = Join-Path (Split-Path -Parent $PSScriptRoot) '.ragforge'
$lock = [IO.File]::Open((Join-Path $folder 'tunnel.lock'), 'OpenOrCreate', 'ReadWrite', 'None')
$agent = $null
try {
    $config = Join-Path $folder 'ngrok.yml'
    $account = Get-Content -LiteralPath (Join-Path $folder 'account.dpapi') -Raw | ConvertFrom-Json
    $ngrok = (Get-Command ngrok.exe -ErrorAction Stop).Source
    $secure = ConvertTo-SecureString -String $account.protectedToken
    try {
        $env:NGROK_AUTHTOKEN = [Net.NetworkCredential]::new('', $secure).Password
        $agent = Start-Process -FilePath $ngrok -PassThru -WindowStyle Hidden -WorkingDirectory $folder -ArgumentList 'start','ragforge','--config',('"' + $config + '"'),'--log=stdout' -RedirectStandardOutput (Join-Path $folder 'ngrok.log') -RedirectStandardError (Join-Path $folder 'ngrok-error.log')
    } finally {
        $env:NGROK_AUTHTOKEN = $null
        $secure.Dispose()
    }
    while (-not $agent.HasExited) {
        if (Test-Path -LiteralPath (Join-Path $folder 'tunnel-stop')) { break }
        Start-Sleep -Milliseconds 300
    }
    if ($agent.HasExited -and $agent.ExitCode -ne 0) {
        throw 'ngrok startup failed. Check .ragforge/ngrok-error.log.'
    }
} finally {
    if ($agent -and -not $agent.HasExited) {
        $agent.Kill()
        $agent.WaitForExit()
    }
    $lock.Dispose()
}
