param(
    [Parameter(Mandatory = $true)]
    [string] $Compiler,
    [string] $Python = 'python',
    [string] $PyInstallerPath,
    [string] $BuildRoot = (Join-Path ([IO.Path]::GetTempPath()) ('bh3-build-' + [guid]::NewGuid().ToString('N')))
)

$ErrorActionPreference = 'Stop'
$code = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$project = Split-Path -Parent $code
$Compiler = (Get-Command -Name $Compiler -ErrorAction Stop).Source
$frames = Get-ChildItem -LiteralPath (Join-Path $project '标记图片') -Filter '*.png' -File |
    Where-Object { $_.Name -match '^\d{2} ' } | Sort-Object Name
$numbers = @($frames | ForEach-Object { [int] $_.Name.Substring(0, 2) })
if (($numbers -join ',') -ne ((1..58) -join ',')) {
    throw '没有找到连续的 01–58 号标记图片。'
}

$buildRootPath = [IO.Path]::GetFullPath($BuildRoot)
$dist = Join-Path $buildRootPath 'dist'
$application = Join-Path $dist 'BH3Daily'
$setup = Join-Path $buildRootPath 'setup'
$release = Join-Path $project '发布'
$icon = Join-Path $code '资源/程序图标.ico'
New-Item -ItemType Directory -Path $setup, $release -Force | Out-Null

$bundle = @(
    '-B', '-m', 'PyInstaller', '--noconfirm', '--onedir', '--windowed', '--uac-admin', '--noupx', '--log-level', 'WARN',
    '--name', 'BH3Daily', '--distpath', $dist, '--workpath', (Join-Path $buildRootPath 'work'),
    '--specpath', $buildRootPath, '--paths', (Join-Path $code '.gui-deps'), '--icon', $icon,
    '--add-data', "${icon}:资源",
    '--add-data', "$(Join-Path $code 'bh3/desktop/qt_theme.qss'):bh3/desktop"
)
foreach ($frame in $frames) {
    $bundle += @('--add-data', "$($frame.FullName):标记图片")
}
$bundle += Join-Path $code 'main.py'

$exe = Join-Path $application 'BH3Daily.exe'
$checkManifest = @'
import sys
from xml.etree import ElementTree
from PyInstaller.utils.win32.winmanifest import read_manifest_from_executable
from PyInstaller.utils.win32.winresource import get_resources

manifest = ElementTree.fromstring(read_manifest_from_executable(sys.argv[1]))
level = manifest.find(".//{*}requestedExecutionLevel")
if level is None or level.get("level") != "requireAdministrator":
    raise SystemExit("Expected requireAdministrator in the executable manifest.")
if 14 not in get_resources(sys.argv[1], [14]):
    raise SystemExit("Expected a Windows icon group in the executable.")
print("EXE manifest: requireAdministrator")
'@

$priorPythonPath = $env:PYTHONPATH
try {
    if ($PyInstallerPath) {
        $env:PYTHONPATH = (Resolve-Path -LiteralPath $PyInstallerPath).Path
    }
    & $Python @bundle
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller 失败，退出码 $LASTEXITCODE。" }
    $checkManifest | & $Python -B -X utf8 - $exe
    if ($LASTEXITCODE -ne 0) { throw "程序启动权限检查失败，退出码 $LASTEXITCODE。" }
} finally {
    $env:PYTHONPATH = $priorPythonPath
}

$packagedFrames = Join-Path $application '_internal/标记图片'
& $Python -B -X utf8 (Join-Path $code 'main.py') --check-frames --frames $packagedFrames
if ($LASTEXITCODE -ne 0) { throw "打包版关键帧检查失败，退出码 $LASTEXITCODE。" }

& $Compiler '/Q' "/DAppFiles=$application" "/O$setup" (Join-Path $PSScriptRoot '安装配置.iss')
if ($LASTEXITCODE -ne 0) { throw "Inno Setup 失败，退出码 $LASTEXITCODE。" }
$packageName = '崩坏3日常清理-Setup.exe'
$pending = Join-Path $release ($packageName + '.pending')
Copy-Item -LiteralPath (Join-Path $setup $packageName) -Destination $pending
Move-Item -LiteralPath $pending -Destination (Join-Path $release $packageName) -Force
Get-Item -LiteralPath (Join-Path $release $packageName)
