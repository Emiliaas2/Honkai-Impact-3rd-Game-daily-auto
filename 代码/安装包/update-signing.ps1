# 在构建账户下保存签名密钥。客户端只能拿到编译进更新器的公钥。
Add-Type -AssemblyName System.Security

function Open-UpdateSigningKey {
    param([string] $Directory, [string] $Release)

    $secret = Join-Path $Directory 'BH3Daily-UpdateKey.dpapi'
    $public = Join-Path $Directory 'BH3Daily-UpdateKey.xml'
    $scope = [Security.Cryptography.DataProtectionScope]::CurrentUser
    $provider = [Security.Cryptography.CspParameters]::new(24)
    $provider.Flags = [Security.Cryptography.CspProviderFlags]::CreateEphemeralKey
    $rsa = [Security.Cryptography.RSACryptoServiceProvider]::new(3072, $provider)
    $rsa.PersistKeyInCsp = $false
    $raw = $null
    try {
        if ([IO.File]::Exists($secret)) {
            $raw = [Security.Cryptography.ProtectedData]::Unprotect([IO.File]::ReadAllBytes($secret), $null, $scope)
            $rsa.ImportCspBlob($raw)
            if ($rsa.PublicOnly -or $rsa.KeySize -ne 3072) { throw '更新签名私钥无效。' }
        } else {
            if ([IO.File]::Exists($public) -or [IO.Directory]::GetFiles($Release, 'BH3Daily-Setup-v*.exe.sig').Length) {
                throw '缺少原更新签名私钥，请在原构建账户中恢复 .build-tools/BH3Daily-UpdateKey.dpapi。'
            }
            Write-Warning '首次创建本机更新签名密钥。后续发布必须保留 .build-tools 中的密钥并使用同一 Windows 账户，否则旧客户端无法验证新包。'
            [IO.Directory]::CreateDirectory($Directory) | Out-Null
            $raw = $rsa.ExportCspBlob($true)
            $encrypted = [Security.Cryptography.ProtectedData]::Protect($raw, $null, $scope)
            # CreateNew 防止并发打包时覆盖另一个进程刚创建的密钥。
            $stream = [IO.File]::Open($secret, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
            try { $stream.Write($encrypted, 0, $encrypted.Length) } finally { $stream.Dispose() }
        }
        $xml = $rsa.ToXmlString($false)
        if ([IO.File]::Exists($public)) {
            if ([IO.File]::ReadAllText($public).Trim() -cne $xml) {
                throw '更新签名公钥与私钥不匹配，请检查 .build-tools 下的原密钥对。'
            }
        } else {
            [IO.File]::WriteAllText($public, $xml, [Text.Encoding]::ASCII)
        }
        return $rsa
    } catch {
        $rsa.Dispose()
        throw
    } finally {
        if ($raw) { [Array]::Clear($raw, 0, $raw.Length) }
    }
}

function Build-UpdateHelper {
    param([string] $Source, [string] $PublicKey, [string] $Icon, [string] $Output, [switch] $TestBuild)

    $csc = Join-Path $env:SystemRoot 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    if (-not (Test-Path -LiteralPath $csc -PathType Leaf)) {
        throw '找不到 .NET Framework 4.x x64 的 C# 编译器 csc.exe。'
    }
    $options = @()
    if ($TestBuild) { $options += '/define:TEST' }
    & $csc /nologo /target:winexe /platform:x64 /r:System.Windows.Forms.dll /codepage:65001 /optimize+ @options `
        "/win32icon:$Icon" "/resource:$PublicKey,BH3Daily.PublicKey" "/out:$Output" $Source
    if ($LASTEXITCODE -ne 0) { throw "更新器编译失败，退出码 $LASTEXITCODE。" }
}

function Write-UpdateSignature {
    param([string] $Package, [Security.Cryptography.RSACryptoServiceProvider] $Key)

    $stream = [IO.File]::OpenRead($Package)
    try {
        $signature = $Key.SignData($stream, 'SHA256')
        [IO.File]::WriteAllBytes("$Package.sig", $signature)
    } finally {
        $stream.Dispose()
    }
}

function Publish-UpdatePackage {
    param([string] $Package, [string] $Destination, [switch] $Replace)

    # 先备好两个文件。若替换过程中出错，恢复旧签名，旧安装包保持原状。
    $pending = "$Destination.$([guid]::NewGuid().ToString('N')).pending"
    $backup = "$pending.backup"
    try {
        [IO.File]::Copy($Package, $pending)
        [IO.File]::Copy("$Package.sig", "$pending.sig")
        if ($Replace -and [IO.File]::Exists("$Destination.sig")) {
            [IO.File]::Replace("$pending.sig", "$Destination.sig", $backup)
        } else {
            [IO.File]::Move("$pending.sig", "$Destination.sig")
        }
        try {
            if ($Replace -and [IO.File]::Exists($Destination)) {
                [IO.File]::Replace($pending, $Destination, "$backup.exe")
            } else {
                [IO.File]::Move($pending, $Destination)
            }
        } catch {
            if ([IO.File]::Exists($backup)) {
                [IO.File]::Replace($backup, "$Destination.sig", "$pending.sig")
            } else {
                [IO.File]::Delete("$Destination.sig")
            }
            throw
        }
        [IO.File]::Delete($backup)
        [IO.File]::Delete("$backup.exe")
    } finally {
        [IO.File]::Delete($pending)
        [IO.File]::Delete("$pending.sig")
    }
}
