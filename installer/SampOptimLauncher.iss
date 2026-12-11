; Inno Setup-скрипт установщика SampOptimLauncher (русская локаль).
; Собирается после PyInstaller:  iscc installer\SampOptimLauncher.iss
; Требуется Inno Setup 6+ (https://jrsoftware.org/).

#define MyAppName "SampOptimLauncher"
#define MyAppVersion "1.1.0"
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
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
ChangesAssociations=no

[Languages]
Name: "russian"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; \
    GroupDescription: "Дополнительные ярлыки:"
Name: "samp"; Description: "Скачать и установить SA-MP (мультиплеер для GTA:SA)"; \
    GroupDescription: "Дополнительно:"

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
[Code]
{ При установке лаунчера опционально скачивается и устанавливает SA-MP
  клиент в каталог GTA San Andreas (задача "самп" включена по умолчанию).
  Источники официального сайта sa-mp.mp (зеркала странницы).
  Установщик SA-MP создаётся NSIS: тихий режим -- /S /D=каталог.
}

const
  SAMP_URL_1 = 'https://gta-multiplayer.cz/downloads/sa-mp-0.3.7-R5-2-MP-install.exe';
  SAMP_URL_2 = 'https://hzgaming.net/downloads/sa-mp-0.3.7-R5-2-MP-install.exe';
  SAMP_URL_3 = 'https://uifserver.net/download/sa-mp-0.3.7-R5-2-MP-install.exe';
  SAMP_FILE = 'sa-mp-0.3.7-R5-2-MP-install.exe';

var
  GtaPage: TInputDirWizardPage;
  SampInstallerPath: String;

function IsValidGtaDir(const Dir: String): Boolean;
begin
  Result := (Dir <> '') and FileExists(AddBackslash(Dir) + 'gta_sa.exe');
end;

function DetectGtaDir: String;
var
  Candidate, SteamPath: String;
  Drive: Char;
  DriveOrd: Integer;
begin
  Result := '';
  { Реестр: Rockstar (DVD-установки) }
  if RegQueryStringValue(HKLM, 'SOFTWARE\Rockstar Games\GTA San Andreas\InstallFolder', 'InstallFolder', Candidate) then
    if IsValidGtaDir(Candidate) then begin Result := Candidate; Exit; end;
  if RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\Rockstar Games\GTA San Andreas\InstallFolder', 'InstallFolder', Candidate) then
    if IsValidGtaDir(Candidate) then begin Result := Candidate; Exit; end;
  { GOG }
  if RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\GOG.com\Games\GTA San Andreas', 'path', Candidate) then
    if IsValidGtaDir(Candidate) then begin Result := Candidate; Exit; end;
  if RegQueryStringValue(HKLM, 'SOFTWARE\GOG.com\Games\GTA San Andreas', 'path', Candidate) then
    if IsValidGtaDir(Candidate) then begin Result := Candidate; Exit; end;
  { Steam: путь берётся из реестра, там двойные слеши }
  if RegQueryStringValue(HKCU, 'Software\Valve\Steam', 'SteamPath', Candidate) then begin
    SteamPath := Candidate;
    StringChangeEx(SteamPath, '/', '\', True);
    Candidate := SteamPath + '\steamapps\common\Grand Theft Auto San Andreas';
    if IsValidGtaDir(Candidate) then begin Result := Candidate; Exit; end;
  end;
  { Типовые каталоги }
  if IsValidGtaDir(ExpandConstant('{commonpf}\Rockstar Games\GTA San Andreas')) then begin
    Result := ExpandConstant('{commonpf}\Rockstar Games\GTA San Andreas'); Exit; end;
  if IsValidGtaDir(ExpandConstant('{commonpf32}\Rockstar Games\GTA San Andreas')) then begin
    Result := ExpandConstant('{commonpf32}\Rockstar Games\GTA San Andreas'); Exit; end;
  if IsValidGtaDir(ExpandConstant('{commonpf}\Steam\steamapps\common\Grand Theft Auto San Andreas')) then begin
    Result := ExpandConstant('{commonpf}\Steam\steamapps\common\Grand Theft Auto San Andreas'); Exit; end;
  if IsValidGtaDir(ExpandConstant('{commonpf32}\Steam\steamapps\common\Grand Theft Auto San Andreas')) then begin
    Result := ExpandConstant('{commonpf32}\Steam\steamapps\common\Grand Theft Auto San Andreas'); Exit; end;
  { Перебор дисков }
  { Pascal Script: в for только целочисленная переменная }
  for DriveOrd := Ord('C') to Ord('Z') do begin
    Drive := Chr(DriveOrd);
    Candidate := Drive + ':\GTA San Andreas';
    if IsValidGtaDir(Candidate) then begin Result := Candidate; Exit; end;
    Candidate := Drive + ':\Games\GTA San Andreas';
    if IsValidGtaDir(Candidate) then begin Result := Candidate; Exit; end;
  end;
end;

procedure InitializeWizard;
begin
  GtaPage := CreateInputDirPage(wpSelectTasks, 'gta',
    'GTA San Andreas',
    'Укажите папку игры GTA San Andreas (там, где лежит gta_sa.exe) — туда будет установлен SA-MP.',
    False, DetectGtaDir);
  GtaPage.Add('Каталог GTA San Andreas:');
  { Тихий режим: страница не активируется, Values[0] остаётся пустым, и
    валидация dir-страницы роняет установку («You must enter a full path», EAbort).
    Подставляем автодетект сразу при создании. }
  GtaPage.Values[0] := DetectGtaDir;
  if GtaPage.Values[0] = '' then
    GtaPage.Values[0] := 'C:\GTA San Andreas';
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = GtaPage.ID) and (not WizardIsTaskSelected('samp'));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  GtaDir: String;
begin
  Result := '';
  SampInstallerPath := '';
  if not WizardIsTaskSelected('samp') then Exit;
  GtaDir := Trim(GtaPage.Values[0]);
  if not IsValidGtaDir(GtaDir) then begin
    Log('SA-MP: каталог GTA не найден — скачивание пропущено');
    Exit;
  end;
  if FileExists(AddBackslash(GtaDir) + 'samp.exe') then begin
    Log('SA-MP: samp.exe уже установлен — обновление пропущено');
    Exit;
  end;
  WizardForm.StatusLabel.Caption := 'Скачивание SA-MP клиента...';
  try
    if DownloadTemporaryFile(SAMP_URL_1, SAMP_FILE, '', nil) > 0 then
      SampInstallerPath := ExpandConstant('{tmp}\') + SAMP_FILE;
  except
    Log('SA-MP: зеркало 1 недоступно');
  end;
  if SampInstallerPath = '' then begin
    try
      if DownloadTemporaryFile(SAMP_URL_2, SAMP_FILE, '', nil) > 0 then
        SampInstallerPath := ExpandConstant('{tmp}\') + SAMP_FILE;
    except
      Log('SA-MP: зеркало 2 недоступно');
    end;
  end;
  if SampInstallerPath = '' then begin
    try
      if DownloadTemporaryFile(SAMP_URL_3, SAMP_FILE, '', nil) > 0 then
        SampInstallerPath := ExpandConstant('{tmp}\') + SAMP_FILE;
    except
      Log('SA-MP: зеркало 3 недоступно');
    end;
  end;
  if SampInstallerPath = '' then
    Log('SA-MP: не удалось скачать ни с одного зеркала');
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
  GtaDir: String;
begin
  if CurStep <> ssPostInstall then Exit;
  if not WizardIsTaskSelected('samp') then Exit;
  GtaDir := Trim(GtaPage.Values[0]);
  if SampInstallerPath = '' then begin
    if (not WizardSilent) and IsValidGtaDir(GtaDir) and
       (not FileExists(AddBackslash(GtaDir) + 'samp.exe')) then
      MsgBox('SA-MP не удалось скачать с зеркал.'#13#13 +
        'Скачайте клиент вручную с https://www.sa-mp.mp/downloads/ и установите его в папку игры.',
        mbInformation, MB_OK);
    Exit;
  end;
  if Exec(SampInstallerPath, '/S /D=' + GtaDir, '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then begin
    if ResultCode <> 0 then begin
      Log(Format('SA-MP: установщик вернул код %d', [ResultCode]));
      if not WizardSilent then begin
        MsgBox('SA-MP не удалось установиться автоматически (код ' + IntToStr(ResultCode) + ').'#13#13 +
          'Установщик будет запущен ещё раз — укажите папку GTA вручную.',
          mbError, MB_OK);
        Exec(SampInstallerPath, '', '', SW_SHOW, ewWaitUntilTerminated, ResultCode);
      end;
    end;
  end else begin
    if not WizardSilent then
      MsgBox('Не удалось запустить установщик SA-MP.', mbError, MB_OK);
  end;
end;
