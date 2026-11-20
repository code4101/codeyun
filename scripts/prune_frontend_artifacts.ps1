# Stable maintenance CLI; forward named PowerShell parameters unchanged.
param([Parameter(Mandatory=$true)][string]$Plan, [switch]$Apply)
& (Join-Path $PSScriptRoot 'deploy/prune_frontend_artifacts.ps1') @PSBoundParameters
