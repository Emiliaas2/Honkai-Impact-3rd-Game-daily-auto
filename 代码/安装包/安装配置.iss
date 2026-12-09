#ifndef AppFiles
  #error 请通过 build.ps1 指定待打包目录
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
Name: "{autoprograms}\崩坏3日常清理"; Filename: "{app}\BH3Daily.exe"
Name: "{autoprograms}\崩坏3日常清理（手动设置）"; Filename: "{app}\BH3Daily.exe"; Parameters: "--gui --no-autostart"

[Run]
Filename: "{app}\BH3Daily.exe"; Description: "打开崩坏3日常清理"; Flags: nowait postinstall skipifsilent shellexec
