#ifndef AppFiles
  #error 请通过 build.ps1 指定待打包目录
#endif
#if VER != EncodeVer(6,7,4)
  #error 请使用 Inno Setup 6.7.4 构建安装包
#endif
#ifndef ReleaseVersion
  #error 请通过 build.ps1 从 VERSION 读取发布版本
#endif

[Setup]
AppId={{CE461AFD-21A9-4CBD-A567-6DF57A94A55E}
AppName=崩坏3日常清理
AppVersion={#ReleaseVersion}
DefaultDirName={localappdata}\Programs\BH3Daily
DefaultGroupName=崩坏3日常清理
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
VersionInfoVersion={#ReleaseVersion}
VersionInfoProductVersion={#ReleaseVersion}
VersionInfoProductTextVersion={#ReleaseVersion}
SetupIconFile=..\资源\程序图标.ico
UninstallDisplayIcon={app}\BH3Daily.exe

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Files]
Source: "{#AppFiles}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\崩坏3日常清理"; Filename: "{app}\BH3Daily.exe"; WorkingDir: "{app}"
Name: "{userdesktop}\崩坏3日常清理"; Filename: "{app}\BH3Daily.exe"; WorkingDir: "{app}"

[Run]
Filename: "{app}\BH3Daily.exe"; Description: "打开崩坏3日常清理"; Flags: nowait postinstall skipifsilent shellexec

[Code]
const
  GenericWrite = $40000000;
  ShareReadWriteDelete = 7;
  OpenExisting = 3;
  SharingViolation = 32;

function CreateFileW(FileName: String; DesiredAccess, ShareMode: Cardinal;
  SecurityAttributes: LongInt; CreationDisposition, Flags: Cardinal;
  TemplateFile: LongInt): LongInt;
  external 'CreateFileW@kernel32.dll stdcall';

function CloseHandle(Handle: LongInt): Boolean;
  external 'CloseHandle@kernel32.dll stdcall';

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  AppExe: String;
  Handle: LongInt;
begin
  Result := '';
  AppExe := ExpandConstant('{app}\BH3Daily.exe');
  if not FileExists(AppExe) then
    Exit;

  { Windows rejects write access while the existing EXE is running. }
  Handle := CreateFileW(AppExe, GenericWrite, ShareReadWriteDelete, 0, OpenExisting, 0, 0);
  if Handle <> -1 then
    CloseHandle(Handle)
  else if DLLGetLastError = SharingViolation then
    Result := '旧版「崩坏3日常清理」仍在运行，或程序文件正被占用。请退出旧版后重新运行安装程序。';
end;
