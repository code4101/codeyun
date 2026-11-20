param(
    [Parameter(Mandatory)][string]$Archive,
    [Parameter(Mandatory)][string]$RootsJson,
    [switch]$Apply
)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
$repository = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..')).TrimEnd('\')
$zip = [IO.Compression.ZipFile]::OpenRead((Resolve-Path -LiteralPath $Archive).Path)
try {
    $reader = [IO.StreamReader]::new($zip.GetEntry('manifest.json').Open())
    try { $manifest = $reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
} finally { $zip.Dispose() }
$byPath = [Collections.Generic.Dictionary[string,object]]::new([StringComparer]::OrdinalIgnoreCase)
foreach ($entry in $manifest) { $byPath.Add([IO.Path]::GetFullPath($entry.source), $entry) }
$targets = [Collections.Generic.List[string]]::new()
$files = [Collections.Generic.List[object]]::new()
foreach ($candidate in (Get-Content -LiteralPath $RootsJson -Raw | ConvertFrom-Json)) {
    if ([string]::IsNullOrWhiteSpace($candidate) -or -not [IO.Path]::IsPathFullyQualified($candidate)) {
        throw 'Deletion requires explicit absolute paths'
    }
    if (-not (Test-Path -LiteralPath $candidate)) { continue }
    $resolved = (Resolve-Path -LiteralPath $candidate).Path.TrimEnd('\')
    if ($resolved -eq [IO.Path]::GetPathRoot($resolved).TrimEnd('\') -or
        $repository -eq $resolved -or $repository.StartsWith($resolved + '\', [StringComparison]::OrdinalIgnoreCase) -or
        $resolved -match '(^|\\)\.git($|\\)') { throw "Protected target: $resolved" }
    $item = Get-Item -LiteralPath $resolved -Force
    $children = if ($item.PSIsContainer) { @(Get-ChildItem -LiteralPath $resolved -Force -Recurse) } else { @() }
    foreach ($child in @($item) + $children) {
        if (($child.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0) { throw "Link: $($child.FullName)" }
        if ($child.PSIsContainer -and $child.Name -eq '.git') { throw "Nested repository: $resolved" }
        if (-not $child.PSIsContainer) { $files.Add($child) }
    }
    $targets.Add($resolved)
}
# Every original byte must still match a verified backup before any deletion.
foreach ($file in $files) {
    $entry = $null
    if (-not $byPath.TryGetValue($file.FullName, [ref]$entry)) { throw "Not backed up: $($file.FullName)" }
    if ($file.Length -ne $entry.size) { throw "Changed size: $($file.FullName)" }
    $stream = [IO.File]::Open($file.FullName, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::None)
    try { $digest = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($stream)).ToLowerInvariant() }
    finally { $stream.Dispose() }
    if ($digest -ne $entry.sha256) { throw "Changed content: $($file.FullName)" }
}
$bytes = ($files | Measure-Object Length -Sum).Sum
[pscustomobject]@{ phase='preview'; roots=$targets.Count; files=$files.Count; bytes=$bytes } | ConvertTo-Json -Compress
if ($Apply) {
    foreach ($target in $targets) {
        Remove-Item -LiteralPath $target -Recurse -Force
        if (Test-Path -LiteralPath $target) { throw "Target remains: $target" }
    }
    [pscustomobject]@{ phase='deleted'; roots=$targets.Count; files=$files.Count; bytes=$bytes } | ConvertTo-Json -Compress
}
