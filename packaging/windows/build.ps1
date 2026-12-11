[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidatePattern('^\d+\.\d+\.\d+$')]
    [string] $Version,
    [string] $Iscc,
    [string] $PublisherSubject
)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../..')).Path
$output = Join-Path $repo 'output/windows'
New-Item -ItemType Directory -Path $output -Force | Out-Null

if (-not $Iscc) {
    $Iscc = (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source
}
if (-not $Iscc) {
    $Iscc = Join-Path ([Environment]::GetEnvironmentVariable('ProgramFiles(x86)')) 'Inno Setup 6/ISCC.exe'
}
if (-not (Test-Path -LiteralPath $Iscc -PathType Leaf)) {
    throw 'Install Inno Setup 6 or pass its ISCC.exe path using -Iscc.'
}
$Iscc = (Resolve-Path -LiteralPath $Iscc).Path

function Invoke-Checked {
    param([string] $Program)
    & $Program @args
    if ($LASTEXITCODE -ne 0) {
        throw "$Program failed with exit code $LASTEXITCODE."
    }
}

$stage = Join-Path $output ("build-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $stage | Out-Null
$oldMode = $env:APP_MODE
$oldDesktop = $env:VITE_MERCES_DESKTOP
$oldDesktopUpdates = $env:VITE_MERCES_DESKTOP_UPDATES
$oldEnvironment = $env:UV_PROJECT_ENVIRONMENT
try {
    $env:UV_PROJECT_ENVIRONMENT = Join-Path $stage '.venv'
    $python = Join-Path $env:UV_PROJECT_ENVIRONMENT 'Scripts/python.exe'
    Invoke-Checked uv sync --project (Join-Path $repo 'backend') --python 3.13 --locked --no-dev
    Invoke-Checked uv pip install --python $python -r (Join-Path $PSScriptRoot 'requirements.txt')
    Invoke-Checked $python -c "import platform; assert platform.machine() == 'AMD64', 'The Windows bundle needs x64 Python'"

    Push-Location (Join-Path $repo 'frontend')
    try {
        $env:APP_MODE = 'local'
        $env:VITE_MERCES_DESKTOP = 'true'
        $env:VITE_MERCES_DESKTOP_UPDATES = if ($PublisherSubject) { 'true' } else { 'false' }
        Invoke-Checked npm.cmd ci
        & npm.cmd run build -- --outDir (Join-Path $stage 'web')
        if ($LASTEXITCODE -ne 0) {
            throw "The frontend build failed with exit code $LASTEXITCODE."
        }
    } finally {
        Pop-Location
    }

    Copy-Item -LiteralPath (Join-Path $repo 'backend/app') -Destination $stage -Recurse
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'launch.py'), (Join-Path $PSScriptRoot 'desktop_update.py'), (Join-Path $repo 'LICENSE') -Destination $stage
    $desktopBuild = @{
        version = $Version
        publisher = $PublisherSubject
    } | ConvertTo-Json -Compress
    [IO.File]::WriteAllText((Join-Path $stage 'desktop-build.json'), $desktopBuild)
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'assets/merces.ico') -Destination $stage
    $fonts = Join-Path $env:UV_PROJECT_ENVIRONMENT 'Lib/site-packages/reportlab/fonts'
    Copy-Item -LiteralPath $fonts -Destination (Join-Path $stage 'reportlab-fonts') -Recurse
    $agreement = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'AGREEMENT.txt') -Raw -Encoding UTF8
    $license = Get-Content -LiteralPath (Join-Path $stage 'LICENSE') -Raw -Encoding UTF8
    $setupAgreement = $agreement + [Environment]::NewLine + [Environment]::NewLine + $license
    [IO.File]::WriteAllText((Join-Path $stage 'setup-agreement.txt'), $setupAgreement, [Text.UTF8Encoding]::new($true))

    $webviewSetup = Join-Path $stage 'MicrosoftEdgeWebview2Setup.exe'
    Invoke-Checked curl.exe --fail --location --silent --show-error --max-time 90 'https://go.microsoft.com/fwlink/p/?LinkId=2124703' --output $webviewSetup
    $signature = Get-AuthenticodeSignature -LiteralPath $webviewSetup
    if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.GetNameInfo('SimpleName', $false) -ne 'Microsoft Corporation') {
        throw 'The WebView2 bootstrapper did not have a valid Microsoft signature.'
    }

    Push-Location $stage
    try {
        $bundleArgs = @(
            '-m', 'spiritus', 'bundle', '--entrypoint', 'launch.py', '--name', 'Merces', '--app-id', 'merces',
            '--app-version', $Version, '--icon', 'merces.ico', '--data', 'web=web', '--data', 'app/data=app/data',
            '--data', 'desktop-build.json=.',
            '--data', 'reportlab-fonts=reportlab/fonts', '--hidden-import', 'uvicorn.loops.asyncio',
            '--hidden-import', 'uvicorn.protocols.http.h11_impl', '--hidden-import', 'uvicorn.lifespan.on'
        )
        Invoke-Checked $python @bundleArgs
        Invoke-Checked $python -c "from pathlib import Path; from spiritus.bundling import check_bundle; check_bundle(Path('dist/Merces'), app_id='merces')"
    } finally {
        Pop-Location
    }

    Invoke-Checked $Iscc "/DStage=$stage" "/DVersion=$Version" "/O$output" (Join-Path $PSScriptRoot 'Merces.iss')
} finally {
    $env:APP_MODE = $oldMode
    $env:VITE_MERCES_DESKTOP = $oldDesktop
    $env:VITE_MERCES_DESKTOP_UPDATES = $oldDesktopUpdates
    $env:UV_PROJECT_ENVIRONMENT = $oldEnvironment
    $resolvedStage = (Resolve-Path -LiteralPath $stage).Path
    $resolvedOutput = (Resolve-Path -LiteralPath $output).Path
    if ((Split-Path -Parent $resolvedStage) -eq $resolvedOutput -and
        (Split-Path -Leaf $resolvedStage) -match '^build-[a-f0-9]{32}$') {
        Remove-Item -LiteralPath $resolvedStage -Recurse -Force
    }
}
