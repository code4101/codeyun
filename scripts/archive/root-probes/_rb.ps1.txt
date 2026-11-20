 = New-Object -ComObject Shell.Application
 = .Namespace(0xA)
 = 0
foreach ( in .Items()) {
  if (.Name -match 'e2b2155630c9|金融监管') { Write-Host .Name, .Path; ++ }
}
Write-Host "checked recycle bin items; matches="
