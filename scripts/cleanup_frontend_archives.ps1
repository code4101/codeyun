<# Preview old verified frontend transport archives; -Apply removes them.
   Recent or open files and archives without a frontend manifest are preserved. #>
[CmdletBinding()]
param([switch]$Apply)
$ErrorActionPreference = 'Stop'
$tempRoot = (Resolve-Path -LiteralPath $env:TEMP).Path
$roots = @($tempRoot, (Join-Path $tempRoot 'codeyun/frontend-delta'), (Join-Path $tempRoot 'codeyun/offline-library-release'))
$before = (Get-PSDrive C).Free
$removed = @()
$verified = @()
foreach ($root in $roots) {
    if (-not (Test-Path -LiteralPath $root)) { continue }
    $resolvedRoot = (Resolve-Path -LiteralPath $root).Path
    if ((Get-Item -LiteralPath $root).Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Linked archive root' }
    foreach ($file in Get-ChildItem -LiteralPath $resolvedRoot -File -Force) {
        if ($resolvedRoot -eq $tempRoot -and $file.Name -notmatch '^codeyun-frontend-(dist|delta)-[0-9]+\.zip$') { continue }
        if ($file.LastWriteTimeUtc -gt [DateTime]::UtcNow.AddHours(-1) -or
            ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) { continue }
        $path = (Resolve-Path -LiteralPath $file.FullName).Path
        if ((Split-Path -Parent $path) -ne $resolvedRoot) { throw 'Archive path escape' }
        $valid = $false
        try {
            # Exclusive read proves that another publisher is not using this file.
            $stream = [IO.File]::Open($path, 'Open', 'Read', 'None')
            try {
                if ($file.Extension -eq '.zip') {
                    $zip = [IO.Compression.ZipArchive]::new($stream, 'Read', $true)
                    try { $valid = $null -ne $zip.GetEntry('.deploy-manifest.json') } finally { $zip.Dispose() }
                }
            } finally { $stream.Dispose() }
            if ($file.Name.EndsWith('.tar.gz')) {
                $entries = @(& "$env:SystemRoot/System32/tar.exe" -tzf $path)
                $valid = $LASTEXITCODE -eq 0 -and 'deployment-manifest.json' -in $entries -and 'index.html' -in $entries
            }
        } catch { continue }
        if (-not $valid) { continue }
        $verified += $path
        if ($Apply) {
            $current = Get-Item -LiteralPath $path
            if ($current.Length -ne $file.Length -or $current.LastWriteTimeUtc -ne $file.LastWriteTimeUtc) { throw 'Archive changed' }
            Remove-Item -LiteralPath $path -Force
            $removed += $path
        }
    }
}
$result = [ordered]@{ apply=[bool]$Apply; verified=$verified; removed=$removed; freed_bytes=((Get-PSDrive C).Free-$before) }
$result | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $tempRoot 'codeyun/disk-audit/archive-cleanup-result.json')
[pscustomobject]@{verified=$verified.Count; removed=$removed.Count; freed_bytes=$result.freed_bytes} | ConvertTo-Json
