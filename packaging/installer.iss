; 基米奈猫娘桌宠 Windows 图形化安装向导脚本 (Inno Setup 6)
#define MyAppName "基米奈桌宠"
#define MyAppVersion "1.1.0"
#define MyAppExeName "JiminaiPet.exe"

[Setup]
AppId={{8D6B4F7A-9B3C-4C4D-94B7-6F9C4B88E101}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher=JiminaiPet
DefaultDirName={localappdata}\Programs\JiminaiPet
DefaultGroupName={#MyAppName}
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=JiminaiPet-{#MyAppVersion}-Setup
SetupIconFile=..\assets\branding\app_icon.ico
Compression=lzma2/fast
SolidCompression=no
WizardStyle=modern
UninstallDisplayIcon={app}\{#MyAppExeName}

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务:"
Name: "autostart"; Description: "开机自动启动基米奈桌宠"; GroupDescription: "附加任务:"; Flags: unchecked

[Files]
Source: "..\dist\JiminaiPet\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "JiminaiPet"; ValueData: """{app}\{#MyAppExeName}"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent
