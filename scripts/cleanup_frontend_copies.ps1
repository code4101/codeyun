<# Remove verified temporary frontend builds; preview by default, keep the newest.
   This never deletes repository outputs or follows filesystem links. #>
[CmdletBinding()]
param([switch]$Apply, [double]$MinAgeHours = 1)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath (Join-Path $env:TEMP 'codeyun')).Path
$audit = Join-Path $root 'disk-audit'
$inventory = Get-ChildItem -LiteralPath $root -Directory -Force |
    Where-Object { $_.Name -like '*dist*' -or $_.Name -like '*release*' }
$eligible = @()
$skipped = @()
foreach ($entry in $inventory) {
    if ([IO.Path]::GetFileName($entry.name) -ne $entry.name) { throw 'Invalid inventory name' }
    $candidate = Join-Path $root $entry.name
    if (-not (Test-Path -LiteralPath $candidate)) { continue }
    $directory = Get-Item -LiteralPath $candidate -Force
    # Other tasks may still be producing a build; never touch recent outputs.
    if ($directory.LastWriteTimeUtc -gt [DateTime]::UtcNow.AddHours(-$MinAgeHours)) { continue }
    $absolute = (Resolve-Path -LiteralPath $candidate).Path
    if ((Split-Path -Parent $absolute) -ne $root -or
        ($directory.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "Unsafe target: $absolute" }
    if (-not (Test-Path -LiteralPath (Join-Path $absolute 'index.html') -PathType Leaf) -or
        -not (Test-Path -LiteralPath (Join-Path $absolute 'assets') -PathType Container)) {
        $skipped += $absolute
        continue
    }
    # Inspect each level before descent, so junctions cannot escape the target.
    $pending = [Collections.Generic.Stack[string]]::new()
    $pending.Push($absolute)
    $files = [Collections.Generic.List[object]]::new()
    $directories = [Collections.Generic.List[string]]::new()
    $unsafe = $false
    while ($pending.Count) {
        $folder = $pending.Pop()
        $directories.Add($folder)
        foreach ($item in Get-ChildItem -LiteralPath $folder -Force) {
            if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
                $item.Name -in @('.git', 'src', 'node_modules', 'package.json') -or
                $item.Extension -in @('.vue', '.tsx', '.ts')) { $unsafe = $true; break }
            if ($item.PSIsContainer) { $pending.Push($item.FullName) }
            else { $files.Add($item) }
        }
        if ($unsafe) { break }
    }
    if ($unsafe) { $skipped += $absolute; continue }
    $eligible += [pscustomobject]@{
        path=$absolute; modified=$directory.LastWriteTimeUtc; files=$files
        directories=$directories; bytes=($files | Measure-Object Length -Sum).Sum
    }
}
$ordered = @($eligible | Sort-Object modified -Descending)
if ($ordered.Count -lt 2) { throw 'Fewer than two verified builds; nothing to remove' }
$keep = $ordered[0].path
$targets = @($ordered | Select-Object -Skip 1)
$before = (Get-PSDrive C).Free
$summary = [ordered]@{
    apply=[bool]$Apply; kept=$keep; count=$targets.Count
    logical_bytes=($targets | Measure-Object bytes -Sum).Sum
    skipped=$skipped; targets=@($targets | ForEach-Object { $_.path })
}
$summary | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $audit 'frontend-cleanup-plan.json')
if ($Apply) {
    foreach ($target in $targets) {
        if ((Resolve-Path -LiteralPath $target.path).Path -eq $keep) { throw 'Keep target mismatch' }
        # Delete only enumerated files, then empty directories. No recursive deletion.
        foreach ($file in $target.files) {
            $current = Get-Item -LiteralPath $file.FullName -Force
            if ($current.Length -ne $file.Length -or $current.LastWriteTimeUtc -ne $file.LastWriteTimeUtc -or
                ($current.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "File changed: $($file.FullName)" }
            Remove-Item -LiteralPath $current.FullName -Force
        }
        foreach ($folder in ($target.directories | Sort-Object Length -Descending)) {
            if (@(Get-ChildItem -LiteralPath $folder -Force).Count) { throw "Directory changed: $folder" }
            Remove-Item -LiteralPath $folder -Force
        }
        Write-Output "Removed: $($target.path)"
    }
}
$summary['free_bytes'] = (Get-PSDrive C).Free
$summary['freed_bytes'] = $summary.free_bytes - $before
$summary | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $audit 'frontend-cleanup-result.json')
[pscustomobject]$summary | Select-Object apply, kept, count, logical_bytes, free_bytes, freed_bytes, skipped | ConvertTo-Json
