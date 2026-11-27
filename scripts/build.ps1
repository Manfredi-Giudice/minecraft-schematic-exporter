# Build the installable extension zip into dist/.
# Usage: .\scripts\build.ps1 [-Blender "C:\path\to\blender.exe"]
param([string]$Blender = $env:BLENDER)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

if (-not $Blender) {
    $cmd = Get-Command blender -ErrorAction SilentlyContinue
    if ($cmd) {
        $Blender = $cmd.Source
    } else {
        # Newest Blender in the default install folder
        $Blender = Get-ChildItem "$env:ProgramFiles\Blender Foundation\*\blender.exe" -ErrorAction SilentlyContinue |
            Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
    }
}
if (-not $Blender) { throw "Blender not found: pass -Blender or set the BLENDER environment variable." }

$src = Join-Path $root "minecraft_schematic"
$dist = Join-Path $root "dist"
New-Item -ItemType Directory -Force $dist | Out-Null
& $Blender --factory-startup --command extension validate $src
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& $Blender --factory-startup --command extension build --source-dir $src --output-dir $dist
exit $LASTEXITCODE
