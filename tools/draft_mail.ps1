# Saves an Outlook draft (classic Outlook, via COM) with result files attached, for you to review and send by hand. It never sends.
# Recipient: first non-empty line of data\safe\mail_to.txt (create it once). Only files under data\safe\ may be attached.
# From the repo root (or F7 in Helix):  .\tools\draft_mail.ps1 [-Path a.csv,b.csv] [-Show]
# Always exits 0 and writes only to stdout, for the same reason as tools/run_sql.py: Helix's :sh hides the output of a failing command.
param(
    [string[]]$Path = @('data\safe\last.csv'),
    [switch]$Show   # open the draft window; default just saves to Drafts
)
$ErrorActionPreference = 'Stop'
function Fail($msg) { Write-Output "ERROR: $msg"; exit 0 }
trap { Fail $_.Exception.Message }   # any other terminating error (ErrorActionPreference Stop) also prints and exits 0

$root = Split-Path -Parent $PSScriptRoot
$safe = [IO.Path]::GetFullPath((Join-Path $root 'data\safe')).TrimEnd('\') + '\'
$maxBytes = 10MB

# Guards first; nothing below this block touches Outlook until they all pass.
$toFile = Join-Path $safe 'mail_to.txt'
$to = $null
if (Test-Path -LiteralPath $toFile) {
    $to = Get-Content -LiteralPath $toFile | Where-Object { $_.Trim() } | Select-Object -First 1
}
if (-not $to) { Fail "No recipient. Create $toFile with one address on the first line (one time), then run again." }
$to = $to.Trim()

$files = @()
foreach ($p in $Path) {
    $full = [IO.Path]::GetFullPath($(if ([IO.Path]::IsPathRooted($p)) { $p } else { Join-Path $root $p }))
    if (-not $full.StartsWith($safe, [StringComparison]::OrdinalIgnoreCase)) { Fail "Refusing $full : only files under $safe may be attached." }
    if (-not (Test-Path -LiteralPath $full -PathType Leaf)) { Fail "File not found: $full" }
    $f = Get-Item -LiteralPath $full
    if ($f.Length -eq 0) { Fail "File is empty: $full" }
    if ($f.Length -gt $maxBytes) { Fail "File is over 10 MB ($([math]::Round($f.Length / 1MB, 1)) MB): $full" }
    $files += $f
}

$subject = '[pmwb] ' + (($files | ForEach-Object Name) -join ', ') + ' ' + (Get-Date -Format 'yyyy-MM-dd HH:mm')
$body = foreach ($f in $files) {
    $line = "$($f.FullName)`r`n  size: $([math]::Round($f.Length / 1KB, 1)) KB"
    if ($f.Extension -ieq '.csv') {
        $n = @([IO.File]::ReadLines($f.FullName)).Count
        $line += "`r`n  data rows: $([math]::Max($n - 1, 0))"
    }
    $line + "`r`n  last write: $($f.LastWriteTime.ToString('yyyy-MM-dd HH:mm'))`r`n"
}

# COM last.
try { $ol = New-Object -ComObject Outlook.Application }
catch { Fail "Cannot start Outlook through COM. Classic Outlook is required ('new Outlook' has no COM). $($_.Exception.Message)" }
$mail = $ol.CreateItem(0)
$mail.To = $to
$mail.Subject = $subject
$mail.Body = $body -join "`r`n"
foreach ($f in $files) { [void]$mail.Attachments.Add($f.FullName) }
$mail.Save()
if ($Show) { $mail.Display() }

$files | ForEach-Object { "Attached: $($_.FullName)" }
"Draft saved in Outlook Drafts: $subject"
