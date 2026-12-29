$ErrorActionPreference = 'Stop'
$folder = Join-Path (Split-Path -Parent $PSScriptRoot) '.ragforge'
New-Item -ItemType Directory -Force -Path $folder | Out-Null
Write-Host 'RAGForge - use only its separate, verified ngrok Free account.'
Write-Host 'No billing details or card are required. Keep other projects on separate accounts.'
Write-Host 'If ngrok reports an account restriction, close this window.'
Write-Host 'Find the assigned Free domain at https://dashboard.ngrok.com/domains'
$domain = (Read-Host 'Assigned domain (example.ngrok-free.dev)').Trim().ToLowerInvariant() -replace '^https://','' -replace '/$',''
if ($domain -notmatch '^[a-z0-9-]+\.ngrok-free\.(dev|app)$') { throw 'An assigned Free development domain is required.' }
$other = $null
try {
    $other = (Invoke-RestMethod -Uri 'http://127.0.0.1:4040/api/endpoints' -TimeoutSec 3).endpoints
} catch {}
if ($other -and $other.url -contains "https://$domain") { throw 'That domain is already being used by a different project.' }
$excluded = Join-Path $folder 'excluded-domain'
if ((Test-Path -LiteralPath $excluded) -and ((Get-Content -Raw -LiteralPath $excluded).Trim() -eq $domain)) {
    throw 'That domain belongs to the original shared host.'
}
Write-Host 'Copy only the token from https://dashboard.ngrok.com/get-started/your-authtoken'
$secure = Read-Host 'Paste the dedicated ngrok authtoken here (hidden)' -AsSecureString
try {
    if ($secure.Length -lt 20) { throw 'An ngrok authtoken is required.' }
    $settings = @{domain=$domain; protectedToken=($secure | ConvertFrom-SecureString)}
    $settings | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $folder 'account.dpapi') -Encoding ASCII
} finally {
    $secure.Dispose()
}
