param([switch]$Execute)
$ErrorActionPreference = 'Stop'
# Only this task's known, previewed OCR pilot files are owned by this script.
$expected = [IO.Path]::GetFullPath((Join-Path ([IO.Path]::GetTempPath()) 'codeyun/video-subtitle-ocr'))
if (-not (Test-Path -LiteralPath $expected)) { Write-Output 'No pilot temporary files remain.'; exit 0 }
$root = (Resolve-Path -LiteralPath $expected).Path
if ($root -ne $expected -or ((Get-Item -LiteralPath $root).Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Unexpected path or link.' }
$names = @('frame-10.jpg','frame-60.jpg','frame-180.jpg','crop-10.png','crop-60.png','crop-180.png','sample.json')
$names += @(50,52,54,56,58,60,62,64,66,68,70,175,177,179,181,183,185) | ForEach-Object { "pilot-$_.png" }
$files = @($names | ForEach-Object {
    $candidate = [IO.Path]::GetFullPath((Join-Path $root $_))
    if ([IO.Path]::GetDirectoryName($candidate) -ne $root) { throw 'Path escaped pilot directory.' }
    if (Test-Path -LiteralPath $candidate) {
        $item = Get-Item -LiteralPath $candidate
        if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Unexpected directory or link.' }
        # Check occupancy before any deletion. A later lock is handled as an error.
        $handle = [IO.File]::Open($candidate, 'Open', 'Read', 'None'); $handle.Dispose()
        $item
    }
})
$files | Select-Object FullName,Length
$bytes = ($files | Measure-Object Length -Sum).Sum
Write-Output "Preview: $($files.Count) files, $bytes bytes; Execute=$Execute"
if (-not $Execute) { exit 0 }
foreach ($file in $files) { Remove-Item -LiteralPath $file.FullName }
if (@(Get-ChildItem -LiteralPath $root -Force).Count -eq 0) { Remove-Item -LiteralPath $root }
Write-Output "Completed: removed $($files.Count) pilot files, $bytes bytes. Source videos and study evidence were outside this scope."
