# 使用一次性密钥、无界面的替身主程序和不注册的 Inno 安装包实测升级。
param([string] $Compiler)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'update-signing.ps1')
$code = Split-Path -Parent $PSScriptRoot
$project = Split-Path -Parent $code
if (-not $Compiler) { $Compiler = Join-Path $project '.build-tools\Inno Setup 6\ISCC.exe' }
$Compiler = (Get-Command -Name $Compiler -ErrorAction Stop).Source
$build = Join-Path $project 'build'
[IO.Directory]::CreateDirectory($build) | Out-Null
$name = 'update-test-' + [guid]::NewGuid().ToString('N')
$root = Join-Path $build $name
$app = Join-Path $root '测试 安装目录'
$data = Join-Path $root '测试 用户数据'
$payload = Join-Path $root 'payload'
$main = Join-Path $app 'BH3Daily.exe'
$helper = Join-Path $app 'BH3Daily.update.exe'
$version = '2027.1.1.10'
$package = Join-Path $root "BH3Daily-Setup-v$version.exe"
$csc = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$utf8 = [Text.UTF8Encoding]::new($true)

function New-TestApplication([string] $Destination, [string] $Number) {
    $source = Join-Path $root 'App.cs'
    [IO.File]::WriteAllText($source, @"
using System.IO;
using System.Reflection;
[assembly: AssemblyVersion("$Number")]
[assembly: AssemblyFileVersion("$Number")]
[assembly: AssemblyInformationalVersion("$Number")]
class App {
    static void Main(string[] args) {
        if (args.Length > 0 && args[0] == "--hold") {
            System.Threading.Thread.Sleep(1200);
            return;
        }
        var dir = System.AppDomain.CurrentDomain.BaseDirectory;
        File.WriteAllText(Path.Combine(dir, "restart.tmp"), "$Number");
        File.Move(Path.Combine(dir, "restart.tmp"), Path.Combine(dir, "restart.txt"));
    }
}
"@, $utf8)
    & $csc /nologo /target:winexe /platform:x64 "/out:$Destination" $source
    if ($LASTEXITCODE) { throw '测试主程序编译失败。' }
}

function Invoke-TestHelper([string] $Path, [string] $Arguments, [bool] $ShouldPass) {
    $errors = Join-Path $root 'stderr.txt'
    $process = Start-Process -FilePath $Path -ArgumentList $Arguments -WindowStyle Hidden `
        -RedirectStandardError $errors -PassThru -WorkingDirectory $root
    $null = $process.Handle
    if (-not $process.WaitForExit(60000)) { throw '更新器测试超时。' }
    $process.WaitForExit()
    if (($process.ExitCode -eq 0) -ne $ShouldPass) {
        throw "更新器返回 $($process.ExitCode)，执行参数 $Arguments。$([IO.File]::ReadAllText($errors))"
    }
}

function Invoke-TestUpgrade([string] $Case, [int] $ParentId, [bool] $ShouldPass) {
    $stage = Join-Path $root "更新 暂存 $Case"
    [IO.Directory]::CreateDirectory($stage) | Out-Null
    Copy-Item -LiteralPath $helper, $package, "$package.sig" -Destination $stage
    # 模拟主程序已经完成验签，但交接后暂存区的文件又被修改。
    if ($Case -eq 'tamper') {
        [IO.File]::AppendAllText((Join-Path $stage (Split-Path -Leaf $package)), 'tamper')
    }
    $arguments = '--apply {0} "{1}" {2} "{3}"' -f $ParentId, $main, $version, $data
    Invoke-TestHelper (Join-Path $stage 'BH3Daily.update.exe') $arguments $ShouldPass
    if (-not $ShouldPass -and (Test-Path -LiteralPath (Join-Path $app 'restart.txt'))) {
        throw '被拒绝的升级不应重启测试主程序。'
    }
}

try {
    New-Item -ItemType Directory -Path $root, $app, $data, $payload | Out-Null
    $settings = Join-Path $data '游戏设置.json'
    [IO.File]::WriteAllText($settings, '{"test":true}')
    $keys = Join-Path $root 'keys'
    $key = Open-UpdateSigningKey -Directory $keys -Release $root 3>$null
    Build-UpdateHelper -Source (Join-Path $PSScriptRoot 'Updater.cs') `
        -PublicKey (Join-Path $keys 'BH3Daily-UpdateKey.xml') `
        -Icon (Join-Path $code '资源\程序图标.ico') -Output $helper -TestBuild
    New-TestApplication (Join-Path $payload 'BH3Daily.exe') $version
    Copy-Item -LiteralPath $helper -Destination $payload
    $iss = Join-Path $root 'test.iss'
    [IO.File]::WriteAllText($iss, @"
[Setup]
AppId=$name
AppName=BH3Daily Update Test
AppVersion=$version
DefaultDirName={src}\unexpected-destination
UsePreviousAppDir=no
Uninstallable=no
CreateUninstallRegKey=no
PrivilegesRequired=lowest
CloseApplications=no
RestartApplications=no
VersionInfoVersion=$version
VersionInfoProductVersion=$version
VersionInfoProductTextVersion=$version
[Files]
Source: "payload\*"; DestDir: "{app}"; Flags: ignoreversion
[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if CompareText(ExpandConstant('{app}'), '$($app.Replace("'", "''"))') <> 0 then
    Result := 'Unexpected installation directory.';
end;
"@, $utf8)
    & $Compiler '/Q' "/O$root" "/FBH3Daily-Setup-v$version" $iss
    if ($LASTEXITCODE) { throw '测试安装包编译失败。' }
    Write-UpdateSignature -Package $package -Key $key
    $verify = '--verify "{0}" {1}' -f $package, $version
    Invoke-TestHelper $helper $verify $true
    Invoke-TestHelper $helper ('--verify "{0}" 2027.1.1.11' -f $package) $false
    $signature = [IO.File]::ReadAllBytes("$package.sig")
    [IO.File]::WriteAllBytes("$package.sig", [byte[]]::new(384))
    Invoke-TestHelper $helper $verify $false
    [IO.File]::WriteAllBytes("$package.sig", $signature)
    $original = [IO.File]::ReadAllBytes($package)
    [IO.File]::AppendAllText($package, 'tamper')
    Invoke-TestHelper $helper $verify $false
    [IO.File]::WriteAllBytes($package, $original)

    New-TestApplication $main '2027.1.1.11'
    $old = Start-Process -FilePath $main -ArgumentList '--hold' -WindowStyle Hidden -Wait -PassThru
    Invoke-TestUpgrade 'downgrade' $old.Id $false
    if ((Get-Item -LiteralPath $main).VersionInfo.FileVersion -ne '2027.1.1.11') { throw '发生降级。' }

    New-TestApplication $main '2027.1.1.9'
    Invoke-TestUpgrade 'tamper' $old.Id $false
    if ((Get-Item -LiteralPath $main).VersionInfo.FileVersion -ne '2027.1.1.9') { throw '使用了被改写的暂存包。' }
    $lock = [IO.File]::Open((Join-Path $data 'BH3Daily.update.lock'), 'OpenOrCreate', 'ReadWrite', 'ReadWrite')
    try { Invoke-TestUpgrade 'busy' $old.Id $false } finally { $lock.Dispose() }
    if ((Get-Item -LiteralPath $main).VersionInfo.FileVersion -ne '2027.1.1.9') { throw '忙碌时覆盖了程序。' }
    $old = Start-Process -FilePath $main -ArgumentList '--hold' -WindowStyle Hidden -PassThru
    Invoke-TestUpgrade 'upgrade' $old.Id $true
    $marker = Join-Path $app 'restart.txt'
    for ($i = 0; $i -lt 100 -and -not [IO.File]::Exists($marker); $i++) { Start-Sleep -Milliseconds 100 }
    if ([IO.File]::ReadAllText($marker) -ne $version) { throw '新版程序没有正确重启。' }
    if ([IO.File]::ReadAllText($settings) -ne '{"test":true}') { throw '用户设置被改写。' }
    Write-Output '独立更新器测试通过，包含验签、篡改拒绝、防降级、占用拦截、静默覆盖、重启与保留数据。'
} finally {
    if ($key) { $key.Dispose() }
    $target = [IO.Path]::GetFullPath($root)
    if ((Split-Path -Parent $target) -ne $build -or (Split-Path -Leaf $target) -ne $name) {
        throw '临时测试目录不在项目 build 下。'
    }
    if (Test-Path -LiteralPath $target) {
        Remove-Item -LiteralPath $target -Recurse -Force
    }
}
