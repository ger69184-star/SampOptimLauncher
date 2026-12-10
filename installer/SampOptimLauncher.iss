; Inno Setup-скрипт установщика SampOptimLauncher (русская локаль).
; Собирается после PyInstaller:  iscc installer\SampOptimLauncher.iss
; Требуется Inno Setup 6+ (https://jrsoftware.org/).

#define MyAppName "SampOptimLauncher"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "SampOptim"
#define MyAppURL "https://github.com/ger69184-star/SampOptimLauncher"
#define MyAppExeName "SampOptimLauncher.exe"

[Setup]
AppId={{8F2C41B7-5D6E-4A93-9C11-2B7E0D5A6E41}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=SampOptimLauncher-Setup-{#MyAppVersion}
SetupIconFile=..\resources\icon.ico
UninstallDisplayIcon={app}\SampOptimLauncher.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
SetupIconFile=
ChangesAssociations=no

[Languages]
Name: "russian"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; \
    GroupDescription: "Дополнительные ярлыки:"

[Files]
; exe собирается командой pyinstaller SampOptimLauncher.spec
Source: "..\dist\{#MyAppExeName}"; DestDir: "{app}"; \
    Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; \
    Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; \
    Description: "Запустить {#MyAppName}"; \
    Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Моды удаляются из игры самим лаунчером (вкладка «Моды»);
; здесь убираются только служебные данные программы, если это переносная копия.
Type: files; Name: "{app}\portable.flag"
Type: dirifempty; Name: "{app}\data"
