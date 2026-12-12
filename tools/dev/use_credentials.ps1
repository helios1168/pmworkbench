# Points run_sql.py at an existing Snowflake credentials JSON, left where it is (never copied into the repo).
# From the repo root:  .\tools\dev\use_credentials.ps1 C:\path\to\credentials.json
# Writes its full path to data\safe\credentials_path.txt (gitignored); only key names are printed, never values.
param([Parameter(Mandatory = $true)][string]$Path)
$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw "no such file: $Path" }
$full = (Resolve-Path -LiteralPath $Path).Path
try { $json = Get-Content -LiteralPath $full -Raw -Encoding UTF8 | ConvertFrom-Json }
catch { throw "$full is not valid JSON" }
if ($json -isnot [pscustomobject]) { throw "$full is not a JSON object" }
$keys = @($json.PSObject.Properties.Name)
Write-Output "keys in ${full}: $($keys -join ', ')"
foreach ($k in "account", "user", "role", "warehouse", "database") {
    if ($keys -notcontains $k) { Write-Warning "missing key: $k" }
}
if (($keys -notcontains "authentication") -and ($keys -notcontains "authenticator")) { Write-Warning "missing key: authentication (or authenticator)" }
$dir = Join-Path $repo "data\safe"
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$out = Join-Path $dir "credentials_path.txt"
[System.IO.File]::WriteAllText($out, $full, (New-Object System.Text.UTF8Encoding($false)))
Write-Output "wrote $out"
Write-Output "The next F5 or sql_session.ps1 uses it; a running sql_session.ps1 must be restarted."
