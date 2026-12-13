; Inno Setup-скрипт установщика SampOptimLauncher (русская локаль).
; Собирается после PyInstaller:  iscc installer\SampOptimLauncher.iss
; Требуется Inno Setup 6+ (https://jrsoftware.org/).

#define MyAppName "SampOptimLauncher"
#define MyAppVersion "1.1.3"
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
; Данные программы удаляются полностью (настройки, кэш, бэкапы, видео).
; Восстановление модов и очистка %APPDATA% выполняются в [Code] через
; SampOptimLauncher.exe --uninstall (см. CurUninstallStepChanged).
Type: files; Name: "{app}\portable.flag"
Type: filesandordirs; Name: "{app}\data"
[Code]
{ Установка SA-MP вместе с лаунчером (задача "samp" включена по умолчанию).

  Пользовательский поток:
    - страница каталога GTA: автодетект (реестр/GOG/Steam+libraryfolders.vdf/
      типовые пути/перебор дисков), кнопка «Автопоиск папки игры»,
      валидация пути перед продолжением (создание папки по запросу);
    - скачивание клиента с зеркал sa-mp.mp (3 адреса);
    - в тихом режиме — NSIS /S /D=каталог; в интерактивном — установщик
      SA-MP открывается сам, папка игры предвыбрана через /D=;
    - после установки проверяется samp.exe, иначе — повтор или открытие
      страницы скачивания.

  Удаление: CurUninstallStepChanged запускает --uninstall (восстановление
  модов, очистка %APPDATA%), затем убираются данные вручную. }

const
  SAMP_URL_1 = 'https://gta-multiplayer.cz/downloads/sa-mp-0.3.7-R5-2-MP-install.exe';
  SAMP_URL_2 = 'https://hzgaming.net/downloads/sa-mp-0.3.7-R5-2-MP-install.exe';
  SAMP_URL_3 = 'https://uifserver.net/download/sa-mp-0.3.7-R5-2-MP-install.exe';
  SAMP_FILE = 'sa-mp-0.3.7-R5-2-MP-install.exe';
  SAMP_SITE = 'https://www.sa-mp.mp/downloads/';

var
  GtaPage: TInputDirWizardPage;
  SampInstallerPath: String;
  { 'already' | 'bad-dir' | 'download-failed' | '' }
  SampSkipReason: String;
  { Обновление поверх установленного лаунчера → установщик удалит себя. }
  AlreadyInstalled: Boolean;
  SelfDelete: Boolean;

function IsValidGtaDir(const Dir: String): Boolean;
begin
  Result := (Dir <> '') and FileExists(AddBackslash(Dir) + 'gta_sa.exe');
end;

function GtaInSteamRoot(const SteamRoot: String): String;
var
  Candidate: String;
begin
  Result := '';
  Candidate := AddBackslash(SteamRoot) + 'steamapps\common\Grand Theft Auto San Andreas';
  if IsValidGtaDir(Candidate) then
    Result := Candidate;
end;

function FindGtaInSteamLibraries(const SteamDir: String): String;
{ Кастомные библиотеки Steam: steamapps\libraryfolders.vdf ("path" "D:\\Games").
  Используется LoadStringsFromFile (TArrayOfString, UTF-8): уsingular
  LoadStringFromFile вторая переменная должна быть AnsiString. }
var
  VdfPath: String;
  Lines: TArrayOfString;
  Line, Lib: String;
  I, P, Idx, J: Integer;
begin
  Result := '';
  VdfPath := AddBackslash(SteamDir) + 'steamapps\libraryfolders.vdf';
  if not FileExists(VdfPath) then Exit;
  if not LoadStringsFromFile(VdfPath, Lines) then Exit;
  for I := 0 to GetArrayLength(Lines) - 1 do begin
    Line := Lines[I];
    P := Pos('"path"', Line);
    if P = 0 then Continue;
    Idx := P + 6;
    while Idx <= Length(Line) do begin
      if Line[Idx] = '"' then Break;
      Idx := Idx + 1;
    end;
    if Idx > Length(Line) then Continue;
    J := Idx + 1;
    while J <= Length(Line) do begin
      if Line[J] = '"' then Break;
      J := J + 1;
    end;
    if J > Length(Line) then Continue;
    Lib := Copy(Line, Idx + 1, J - Idx - 1);
    StringChangeEx(Lib, '\\', '\', True);
    Result := GtaInSteamRoot(Lib);
    if Result <> '' then Exit;
  end;
end;

function DetectGtaDir: String;
var
  Candidate, SteamPath, SteamDir: String;
  Drive: Char;
  DriveOrd: Integer;
begin
  Result := '';
  { Реестр: Rockstar (DVD-установки) }
  if RegQueryStringValue(HKLM, 'SOFTWARE\Rockstar Games\GTA San Andreas\InstallFolder', 'InstallFolder', Candidate) then
    if IsValidGtaDir(Candidate) then begin Result := Candidate; Exit; end;
  if RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\Rockstar Games\GTA San Andreas\InstallFolder', 'InstallFolder', Candidate) then
    if IsValidGtaDir(Candidate) then begin Result := Candidate; Exit; end;
  if RegQueryStringValue(HKCU, 'SOFTWARE\Rockstar Games\GTA San Andreas\InstallFolder', 'InstallFolder', Candidate) then
    if IsValidGtaDir(Candidate) then begin Result := Candidate; Exit; end;
  { GOG }
  if RegQueryStringValue(HKLM, 'SOFTWARE\WOW6432Node\GOG.com\Games\GTA San Andreas', 'path', Candidate) then
    if IsValidGtaDir(Candidate) then begin Result := Candidate; Exit; end;
  if RegQueryStringValue(HKLM, 'SOFTWARE\GOG.com\Games\GTA San Andreas', 'path', Candidate) then
    if IsValidGtaDir(Candidate) then begin Result := Candidate; Exit; end;
  { Steam: реестр + все библиотеки из libraryfolders.vdf }
  if RegQueryStringValue(HKCU, 'Software\Valve\Steam', 'SteamPath', Candidate) then begin
    SteamPath := Candidate;
    StringChangeEx(SteamPath, '/', '\', True);
    Result := GtaInSteamRoot(SteamPath);
    if Result <> '' then Exit;
    Result := FindGtaInSteamLibraries(SteamPath);
    if Result <> '' then Exit;
  end;
  SteamDir := ExpandConstant('{commonpf}\Steam');
  Result := FindGtaInSteamLibraries(SteamDir);
  if Result <> '' then Exit;
  SteamDir := ExpandConstant('{commonpf32}\Steam');
  Result := FindGtaInSteamLibraries(SteamDir);
  if Result <> '' then Exit;
  { Типовые каталоги }
  if IsValidGtaDir(ExpandConstant('{commonpf}\Rockstar Games\GTA San Andreas')) then begin
    Result := ExpandConstant('{commonpf}\Rockstar Games\GTA San Andreas'); Exit; end;
  if IsValidGtaDir(ExpandConstant('{commonpf32}\Rockstar Games\GTA San Andreas')) then begin
    Result := ExpandConstant('{commonpf32}\Rockstar Games\GTA San Andreas'); Exit; end;
  if IsValidGtaDir(ExpandConstant('{commonpf}\Steam\steamapps\common\Grand Theft Auto San Andreas')) then begin
    Result := ExpandConstant('{commonpf}\Steam\steamapps\common\Grand Theft Auto San Andreas'); Exit; end;
  if IsValidGtaDir(ExpandConstant('{commonpf32}\Steam\steamapps\common\Grand Theft Auto San Andreas')) then begin
    Result := ExpandConstant('{commonpf32}\Steam\steamapps\common\Grand Theft Auto San Andreas'); Exit; end;
  { Перебор дисков: нестандартные расположения }
  { Pascal Script: в for только целочисленная переменная }
  for DriveOrd := Ord('C') to Ord('Z') do begin
    Drive := Chr(DriveOrd);
    Candidate := Drive + ':\GTA San Andreas';
    if IsValidGtaDir(Candidate) then begin Result := Candidate; Exit; end;
    Candidate := Drive + ':\Games\GTA San Andreas';
    if IsValidGtaDir(Candidate) then begin Result := Candidate; Exit; end;
    Candidate := Drive + ':\SteamLibrary\steamapps\common\Grand Theft Auto San Andreas';
    if IsValidGtaDir(Candidate) then begin Result := Candidate; Exit; end;
    Candidate := Drive + ':\Steam\steamapps\common\Grand Theft Auto San Andreas';
    if IsValidGtaDir(Candidate) then begin Result := Candidate; Exit; end;
    Candidate := Drive + ':\Program Files\Rockstar Games\GTA San Andreas';
    if IsValidGtaDir(Candidate) then begin Result := Candidate; Exit; end;
    Candidate := Drive + ':\Program Files (x86)\Rockstar Games\GTA San Andreas';
    if IsValidGtaDir(Candidate) then begin Result := Candidate; Exit; end;
  end;
end;

procedure DetectButtonClick(Sender: TObject);
var
  D: String;
begin
  D := DetectGtaDir;
  if D <> '' then begin
    GtaPage.Values[0] := D;
    MsgBox('Найден каталог:'#13 + D, mbInformation, MB_OK);
  end else
    MsgBox('Автопоиск не нашёл GTA San Andreas.'#13 +
      'Укажите папку вручную — там, где лежит gta_sa.exe.', mbInformation, MB_OK);
end;

procedure InitializeWizard;
var
  DetectBtn: TButton;
begin
  GtaPage := CreateInputDirPage(wpSelectTasks, 'gta',
    'GTA San Andreas',
    'Укажите папку игры GTA San Andreas (там, где лежит gta_sa.exe) — туда будет установлен SA-MP.',
    False, DetectGtaDir);
  GtaPage.Add('Каталог GTA San Andreas:');
  { В тихом режиме страница не активируется, Values[0] остаётся пустым, и
    валидация dir-страницы роняет установку («You must enter a full path», EAbort).
    Подставляем автодетект сразу при создании. }
  GtaPage.Values[0] := DetectGtaDir;
  if GtaPage.Values[0] = '' then
    GtaPage.Values[0] := 'C:\GTA San Andreas';
  DetectBtn := TButton.Create(GtaPage);
  DetectBtn.Parent := GtaPage.Surface;
  DetectBtn.Left := ScaleX(8);
  DetectBtn.Top := ScaleY(130);
  DetectBtn.Width := ScaleX(210);
  DetectBtn.Height := ScaleY(27);
  DetectBtn.Caption := 'Автопоиск папки игры';
  DetectBtn.OnClick := @DetectButtonClick;
end;

procedure CurPageChanged(CurPageID: Integer);
var
  D: String;
begin
  { Автовыбор: если путь пуст/неверен — повторяем автодетект при входе. }
  if CurPageID = GtaPage.ID then
    if not IsValidGtaDir(Trim(GtaPage.Values[0])) then begin
      D := DetectGtaDir;
      if D <> '' then
        GtaPage.Values[0] := D;
    end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Dir: String;
begin
  Result := True;
  if (CurPageID <> GtaPage.ID) or (not WizardIsTaskSelected('samp')) then Exit;
  Dir := Trim(GtaPage.Values[0]);
  if Dir = '' then begin
    MsgBox('Укажите папку GTA San Andreas или нажмите «Автопоиск папки игры».',
      mbError, MB_OK);
    Result := False;
    Exit;
  end;
  if not DirExists(Dir) then begin
    if MsgBox('Папка не существует:'#13 + Dir + #13#13 + 'Создать её?',
        mbConfirmation, MB_YESNO) = IDYES then begin
      if not ForceDirectories(Dir) then begin
        MsgBox('Не удалось создать папку:'#13 + Dir, mbError, MB_OK);
        Result := False;
        Exit;
      end;
    end else begin
      Result := False;
      Exit;
    end;
  end;
  if not FileExists(AddBackslash(Dir) + 'gta_sa.exe') then begin
    MsgBox('В папке нет gta_sa.exe:'#13 + Dir + #13#13 +
      'SA-MP устанавливается только в каталог игры GTA San Andreas.'#13 +
      'Нажмите «Автопоиск папки игры» или выберите другую папку.', mbError, MB_OK);
    Result := False;
  end;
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
  SampSkipReason := '';
  if not WizardIsTaskSelected('samp') then Exit;
  GtaDir := Trim(GtaPage.Values[0]);
  if not IsValidGtaDir(GtaDir) then begin
    SampSkipReason := 'bad-dir';
    Log('SA-MP: каталог GTA не найден — скачивание пропущено');
    Exit;
  end;
  if FileExists(AddBackslash(GtaDir) + 'samp.exe') then begin
    SampSkipReason := 'already';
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
  if SampInstallerPath = '' then begin
    SampSkipReason := 'download-failed';
    Log('SA-MP: не удалось скачать ни с одного зеркала');
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
  GtaDir, Args: String;
  ShowCmd: Integer;
begin
  if CurStep = ssInstall then begin
    { Копирование файлов ещё не начиналось — проверяем прошлую установку. }
    AlreadyInstalled := FileExists(ExpandConstant('{app}\{#MyAppExeName}'));
    Exit;
  end;
  if CurStep <> ssPostInstall then Exit;
  if AlreadyInstalled then
    SelfDelete := True;
  if not WizardIsTaskSelected('samp') then Exit;
  GtaDir := Trim(GtaPage.Values[0]);
  if SampInstallerPath = '' then begin
    { Никогда не пропускаем молча: причина всегда проговаривается. }
    if (not WizardSilent) and (SampSkipReason = 'bad-dir') then
      MsgBox('Каталог GTA San Andreas не найден или указан неверно,'#13 +
        'поэтому SA-MP не был установлен.'#13#13 +
        'Укажите папку с gta_sa.exe (кнопка «Автопоиск папки игры») или '#13 +
        'установите SA-MP вручную: ' + SAMP_SITE, mbInformation, MB_OK);
    if (not WizardSilent) and (SampSkipReason = 'download-failed') then
      if MsgBox('Не удалось скачать SA-MP с зеркал.'#13#13 +
          'Открыть страницу скачивания?', mbConfirmation, MB_YESNO) = IDYES then
        ShellExec('open', SAMP_SITE, '', '', SW_SHOW, ewNoWait, ResultCode);
    Exit;
  end;
  { Тихий режим — полный автопилот; интерактивный — окно SA-MP с
    предвыбранной папкой игры (пользователь видит и подтверждает установку). }
  if WizardSilent then begin
    Args := '/S /D=' + GtaDir;
    ShowCmd := SW_HIDE;
  end else begin
    Args := '/D=' + GtaDir;
    ShowCmd := SW_SHOW;
  end;
  if Exec(SampInstallerPath, Args, '', ShowCmd, ewWaitUntilTerminated, ResultCode) then begin
    if FileExists(AddBackslash(GtaDir) + 'samp.exe') then begin
      Log('SA-MP: установлен в ' + GtaDir);
      if not WizardSilent then
        MsgBox('SA-MP успешно установлен:'#13 + GtaDir, mbInformation, MB_OK);
    end else begin
      Log(Format('SA-MP: завершён с кодом %d, но samp.exe нет', [ResultCode]));
      if not WizardSilent then begin
        if MsgBox('SA-MP не установился (код ' + IntToStr(ResultCode) + ').'#13#13 +
            'Повторить установщик с предвыбранной папкой?',
            mbConfirmation, MB_YESNO) = IDYES then begin
          Exec(SampInstallerPath, '/D=' + GtaDir, '', SW_SHOW,
            ewWaitUntilTerminated, ResultCode);
          if not FileExists(AddBackslash(GtaDir) + 'samp.exe') then
            MsgBox('SA-MP всё ещё не установлен.'#13#13 +
              'Скачайте клиент вручную: ' + SAMP_SITE, mbInformation, MB_OK);
        end else if MsgBox('Открыть страницу скачивания SA-MP?',
            mbConfirmation, MB_YESNO) = IDYES then
          ShellExec('open', SAMP_SITE, '', '', SW_SHOW, ewNoWait, ResultCode);
      end;
    end;
  end else begin
    Log('SA-MP: не удалось запустить установщик');
    if not WizardSilent then
      MsgBox('Не удалось запустить установщик SA-MP.'#13#13 +
        'Скачайте клиент вручную: ' + SAMP_SITE, mbError, MB_OK);
  end;
end;

procedure DelDataKeepingConfig(const Dir: String);
var
  FindRec: TFindRec;
begin
  if not DirExists(Dir) then Exit;
  if FindFirst(Dir + '\*', FindRec) then begin
    try
      repeat
        if (FindRec.Name <> '.') and (FindRec.Name <> '..') and
           (FindRec.Name <> 'config.json') then
          DelTree(Dir + '\' + FindRec.Name, True, True, True);
      until not FindNext(FindRec);
    finally
      FindClose(FindRec);
    end;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  ExePath: String;
  RC: Integer;
begin
  if CurUninstallStep = usUninstall then begin
    { Восстановление модов + очистка %APPDATA% самим лаунчером.
      Флаг --from-uninstaller запрещает ему запускать этот же деинсталлятор
      повторно (защита от рекурсии). }
    ExePath := ExpandConstant('{app}\{#MyAppExeName}');
    if FileExists(ExePath) then
      Exec(ExePath, '--uninstall --from-uninstaller', '', SW_HIDE,
        ewWaitUntilTerminated, RC);
    { Данные убираем, но config.json (избранные/импортированные серверы,
      история, настройки) сохраняем — переживают переустановку. }
    DelDataKeepingConfig(ExpandConstant('{app}\data'));
    DelDataKeepingConfig(ExpandConstant('{userappdata}\SampOptimLauncher'));
  end;
end;

procedure DeinitializeSetup();
var
  RC: Integer;
begin
  { Обновление поверх установленного лаунчера: после завершения
    установщик удаляет сам себя — ping даёт процессу освободить
    файл, затем del его удаляет. Свежая установка — файл остаётся. }
  if SelfDelete then
    Exec(ExpandConstant('{cmd}'),
      '/C ping -n 4 127.0.0.1 >nul & del /F /Q "' + ExpandConstant('{src}') + '"',
      '', SW_HIDE, ewNoWait, RC);
end;
