param(
    [Parameter(Mandatory = $true)]
    [string] $Compiler,
    [string] $Python = 'python',
    [string] $PyInstallerPath,
    [string] $BuildRoot = (Join-Path ([IO.Path]::GetTempPath()) ('bh3-build-' + [guid]::NewGuid().ToString('N'))),
    [string] $ReleaseVersion
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'update-signing.ps1')
$code = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$project = Split-Path -Parent $code
$version = if ($ReleaseVersion) { $ReleaseVersion } else {
    [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'VERSION')).Trim()
}
$releaseDate = [datetime]::MinValue
if ($version -notmatch '^(?<date>[1-9][0-9]{3}\.[1-9][0-9]?\.[1-9][0-9]?)\.(?<revision>[1-9][0-9]{0,4})$' -or
    [int] $Matches.revision -gt [uint16]::MaxValue -or
    -not [datetime]::TryParseExact($Matches.date, 'yyyy.M.d', [cultureinfo]::InvariantCulture,
        [Globalization.DateTimeStyles]::None, [ref] $releaseDate)) {
    throw 'VERSION 必须使用有效的「年.月.日.序号」，序号为 1 到 65535。'
}
$packageBaseName = "BH3Daily-Setup-v$version"
$Compiler = (Get-Command -Name $Compiler -ErrorAction Stop).Source
$frames = Get-ChildItem -LiteralPath (Join-Path $project '标记图片') -Filter '*.png' -File |
    Where-Object { $_.Name -cmatch '^\d{2}[a-z]? ' } | Sort-Object Name
$numbers = @($frames | ForEach-Object { $_.BaseName.Split(' ')[0] })
$expected = @(1..84 | ForEach-Object { '{0:D2}' -f $_ }) + '06a', '06b', '08a', '13a', '13b', '13c', '13d', '13e', '13f', '13g', '28a', '40a', '42a', '57a', '57b', '60a', '61a', '61b', '62a', '63a', '63b'
if (($numbers -join ',') -ne (($expected | Sort-Object) -join ',')) {
    throw '01–84、06a、06b、08a、13a–13g、28a、40a、42a、57a、57b、60a、61a、61b、62a、63a 或 63b 号标记图片缺失或重复。'
}

$buildRootPath = [IO.Path]::GetFullPath($BuildRoot)
$dist = Join-Path $buildRootPath 'dist'
$application = Join-Path $dist 'BH3Daily'
$setup = Join-Path $buildRootPath 'setup'
$release = Join-Path $project '发布'
$icon = Join-Path $code '资源/程序图标.ico'
New-Item -ItemType Directory -Path $setup, $release -Force | Out-Null

$versionFile = Join-Path $buildRootPath 'version-info.txt'
$versionText = Join-Path $buildRootPath 'release-version.txt'
[IO.File]::WriteAllText($versionText, $version, [Text.Encoding]::ASCII)
$versionTuple = $version.Replace('.', ', ')
[IO.File]::WriteAllText($versionFile, @"
VSVersionInfo(
    ffi=FixedFileInfo(filevers=($versionTuple), prodvers=($versionTuple),
                      mask=0x3f, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
    kids=[
        StringFileInfo([StringTable('080404B0', [
            StringStruct('FileDescription', '崩坏3日常清理'),
            StringStruct('FileVersion', '$version'),
            StringStruct('OriginalFilename', 'BH3Daily.exe'),
            StringStruct('ProductName', '崩坏3日常清理'),
            StringStruct('ProductVersion', '$version'),
        ])]),
        VarFileInfo([VarStruct('Translation', [0x0804, 1200])]),
    ],
)
"@)

$bundle = @(
    '-B', '-m', 'PyInstaller', '--noconfirm', '--onedir', '--windowed', '--uac-admin', '--noupx', '--log-level', 'WARN',
    '--name', 'BH3Daily', '--distpath', $dist, '--workpath', (Join-Path $buildRootPath 'work'),
    '--specpath', $buildRootPath, '--icon', $icon,
    '--version-file', $versionFile,
    '--add-data', "${versionText}:.",
    '--add-data', "${icon}:资源",
    '--add-data', "$(Join-Path $code 'bh3/desktop/qt_theme.qss'):bh3/desktop"
)
# 在独立目录使用稳定的数字文件名，避免覆盖安装时旧版同号图片参与识别。
$frameStage = Join-Path $buildRootPath 'frames'
New-Item -ItemType Directory -Path $frameStage -Force | Out-Null
foreach ($frame in $frames) {
    $target = Join-Path $frameStage ($frame.BaseName.Split(' ')[0] + '.png')
    Copy-Item -LiteralPath $frame.FullName -Destination $target
    $bundle += @('--add-data', "${target}:标记图片/日常")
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
    $paths = @()
    if ($PyInstallerPath) { $paths += (Resolve-Path -LiteralPath $PyInstallerPath).Path }
    $guiDeps = Join-Path $code '.gui-deps'
    if (Test-Path -LiteralPath $guiDeps -PathType Container) { $paths += $guiDeps }
    if ($priorPythonPath) { $paths += $priorPythonPath }
    $env:PYTHONPATH = $paths -join [IO.Path]::PathSeparator
    & $Python -B -X utf8 (Join-Path $PSScriptRoot 'check_build.py')
    if ($LASTEXITCODE -ne 0) { throw "构建依赖版本检查失败，退出码 $LASTEXITCODE。" }
    & $Python @bundle
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller 失败，退出码 $LASTEXITCODE。" }
    $checkManifest | & $Python -B -X utf8 - $exe
    if ($LASTEXITCODE -ne 0) { throw "程序启动权限检查失败，退出码 $LASTEXITCODE。" }
} finally {
    $env:PYTHONPATH = $priorPythonPath
}

$packagedFrames = Join-Path $application '_internal/标记图片/日常'
if ([IO.File]::ReadAllText((Join-Path $application '_internal/release-version.txt')) -cne $version) {
    throw '安装版更新检查使用的版本号不匹配。'
}
& $Python -B -X utf8 (Join-Path $code 'main.py') --check-frames --frames $packagedFrames
if ($LASTEXITCODE -ne 0) { throw "打包版关键帧检查失败，退出码 $LASTEXITCODE。" }

$packageName = "$packageBaseName.exe"
$packageSource = Join-Path $setup $packageName
$updater = Join-Path $application 'BH3Daily.update.exe'
$keyDirectory = Join-Path $project '.build-tools'
$key = Open-UpdateSigningKey -Directory $keyDirectory -Release $release
try {
    Build-UpdateHelper -Source (Join-Path $PSScriptRoot 'Updater.cs') -Icon $icon -Output $updater `
        -PublicKey (Join-Path $keyDirectory 'BH3Daily-UpdateKey.xml')

    & $Compiler '/Q' "/DAppFiles=$application" "/DReleaseVersion=$version" "/O$setup" "/F$packageBaseName" `
        (Join-Path $PSScriptRoot '安装配置.iss')
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup 失败，退出码 $LASTEXITCODE。" }

    foreach ($executable in (Get-Item -LiteralPath $exe, $packageSource)) {
        $info = $executable.VersionInfo
        if (([string] $info.FileVersion).Trim() -ne $version -or ([string] $info.ProductVersion).Trim() -ne $version) {
            throw "$($executable.Name) 的文件版本或产品版本与目标版本 $version 不一致。"
        }
    }
    Write-UpdateSignature -Package $packageSource -Key $key
} finally {
    $key.Dispose()
}

$verify = Start-Process -FilePath $updater -ArgumentList "--verify `"$packageSource`" $version" `
    -WindowStyle Hidden -PassThru -Wait
if ($verify.ExitCode -ne 0) { throw "更新器未通过安装包签名验证，退出码 $($verify.ExitCode)。" }

$destination = Join-Path $release $packageName
Publish-UpdatePackage -Package $packageSource -Destination $destination -Replace:(-not $ReleaseVersion)
Get-Item -LiteralPath $destination, "$destination.sig"
