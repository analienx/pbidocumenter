# Pack the frozen Windows build into a zip. Browsers, SmartScreen and mail
# gateways block a bare .exe download far more often than a .zip.
#   pwsh -File scripts/windows_bundle.ps1 -Exe dist/pbip_documenter.exe -Version 6.0.0 -OutDir dist
param(
    [Parameter(Mandatory = $true)][string]$Exe,
    [Parameter(Mandatory = $true)][string]$Version,
    [string]$OutDir = "dist"
)

$ErrorActionPreference = "Stop"
$version = $Version.TrimStart("v")
$stage = Join-Path $OutDir "pbip-documenter-$version-windows"
if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
New-Item -ItemType Directory -Force -Path $stage, (Join-Path $stage "Reports"),
    (Join-Path $stage "Exported Documents") | Out-Null

Copy-Item $Exe (Join-Path $stage "pbip_documenter.exe")
Copy-Item (Join-Path $PSScriptRoot "Run Full Mode.bat") (Join-Path $stage "PBIP Documenter - Full Mode.bat")

@"
PBIP Documenter $version - standalone Windows build

1. Unblock: right-click the zip you downloaded, Properties, tick Unblock, OK.
   Then extract this whole folder (keep the files together).
2. Put your Power BI PBIP project folder into "Reports".
3. Double-click pbip_documenter.exe for a concise specification, or
   "PBIP Documenter - Full Mode.bat" for the full one.
4. The Word document appears in "Exported Documents".

Windows may warn that the publisher is unknown: the build is not code-signed.
It needs no Python and no Power BI Desktop, and it never writes to your project.

Run the same command again after a model or report change and the next version
keeps everything you wrote in Word yourself. Command-line help:

    pbip_documenter.exe --help

Documentation: https://github.com/analienx/pbidocumenter
Licence: Apache-2.0
"@ | Set-Content -Path (Join-Path $stage "README.txt") -Encoding UTF8

"Put your PBIP project folder here, next to this file." |
    Set-Content -Path (Join-Path $stage "Reports\PUT YOUR PBIP PROJECT HERE.txt") -Encoding UTF8

$zip = Join-Path $OutDir "pbip-documenter-$version-windows.zip"
if (Test-Path $zip) { Remove-Item -Force $zip }
Compress-Archive -Path (Join-Path $stage "*") -DestinationPath $zip -CompressionLevel Optimal
Remove-Item -Recurse -Force $stage
Write-Host "[bundle] $zip  ($([math]::Round((Get-Item $zip).Length / 1MB, 2)) MB)"
