param([Parameter(Mandatory=$true)][string]$Plan, [switch]$Apply)
$ErrorActionPreference = 'Stop'
$data = Get-Content -LiteralPath $Plan -Raw | ConvertFrom-Json
$root = (Resolve-Path -LiteralPath $data.root).Path.TrimEnd('\')
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$expected = Join-Path $repo 'frontend\public\plugins\project-graph'
if ($root -ne $expected) { throw "Unexpected cleanup root: $root" }
$rootItem = Get-Item -LiteralPath $root
if ($rootItem.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Cleanup root is a link' }
$targets = @()
foreach ($name in $data.files) {
    $path = (Resolve-Path -LiteralPath $name).Path
    if (-not $path.StartsWith($root + '\', [StringComparison]::OrdinalIgnoreCase)) { throw 'Path escapes cleanup root' }
    $item = Get-Item -LiteralPath $path
    if ($item.PSIsContainer) { throw 'Only individual generated files may be deleted' }
    $parent = $item
    while ($parent.FullName -ne $root) {
        if ($parent.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Cleanup path contains a link' }
        if ($parent -is [IO.DirectoryInfo]) { $parent = $parent.Parent } else { $parent = $parent.Directory }
        if ($null -eq $parent) { throw 'Invalid cleanup boundary' }
    }
    # Check exclusive access before deleting any file.
    $stream = [IO.File]::Open($path, 'Open', 'ReadWrite', 'None')
    $stream.Dispose()
    $targets += $item
}
$bytes = ($targets | Measure-Object -Property Length -Sum).Sum
Write-Output ("Preview: {0} files, {1} bytes under {2}" -f $targets.Count, $bytes, $root)
if ($Apply) {
    foreach ($item in $targets) { Remove-Item -LiteralPath $item.FullName -Force }
    Write-Output ("Removed: {0} files, {1} bytes" -f $targets.Count, $bytes)
}
