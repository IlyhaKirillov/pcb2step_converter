; Установщик PCB 2 STEP Converter (Inno Setup 6).
; Собирается из build.ps1:  ISCC /DAppVersion=1.4 /DDist=<папка exe> /DOutDir=<папка release> installer.iss
; Ставит программу для текущего пользователя в %LOCALAPPDATA%\Programs — права администратора не нужны,
; settings.json рядом с exe можно править без админа.

#ifndef AppVersion
  #define AppVersion "dev"
#endif
#ifndef Dist
  #define Dist "dist\pcb_step_plus"
#endif
#ifndef OutDir
  #define OutDir "release"
#endif

; AppName и AppId подменяются только при проверке обновления (тестовая копия рядом с настоящей)
#ifndef AppName
  #define AppName "PCB 2 STEP Converter"
#endif
#ifndef AppId
  #define AppId "AB38FFC5-DEB0-4317-A5E3-F5E2CB5B7033"
#endif
#define AppExe "pcb_step_plus.exe"

[Setup]
; AppId не менять: по нему новая версия ставится поверх старой, а не рядом
AppId={{{#AppId}}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Bauman Racing Team
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir={#OutDir}
OutputBaseFilename=pcb_step_plus_v{#AppVersion}_setup
SetupIconFile=assets\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
WizardImageFile=assets\wizard_large.bmp
WizardSmallImageFile=assets\wizard_small.bmp
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#Dist}\*"; DestDir: "{app}"; Excludes: "settings.json"; Flags: ignoreversion recursesubdirs createallsubdirs
; общие настройки команды: при обновлении не затирать, если их уже поменяли на этом компьютере
Source: "{#Dist}\settings.json"; DestDir: "{app}"; Flags: onlyifdoesntexist uninsneveruninstall

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autoprograms}\{#AppName} — инструкция"; Filename: "{app}\Инструкция.txt"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
; обновление по кнопке в программе: новая версия открывается сама
Filename: "{app}\{#AppExe}"; Parameters: "--updated"; Flags: nowait; Check: IsUpdate

[UninstallDelete]
; скачанный голосовой ввод (voice.py); при обновлении раздел не выполняется, пакет остаётся
Type: filesandordirs; Name: "{localappdata}\pcb_step_plus\voice"

[Code]
// Обновление из программы (updater.py, launch): /UPDATEPID — процесс, закрытия которого ждём,
// /UPDATEREADY — файл-сигнал «установщик запустился», после него программа закрывается.
const
  SYNCHRONIZE = $00100000;

var
  ProgramClosed, Installed: Boolean;

function OpenProcess(Access: DWORD; Inherit: BOOL; Pid: DWORD): THandle;
  external 'OpenProcess@kernel32.dll stdcall';
function WaitForSingleObject(H: THandle; Ms: DWORD): DWORD;
  external 'WaitForSingleObject@kernel32.dll stdcall';
function CloseHandle(H: THandle): BOOL;
  external 'CloseHandle@kernel32.dll stdcall';

function IsUpdate: Boolean;
begin
  Result := ExpandConstant('{param:UPDATEPID|}') <> '';
end;

function InitializeSetup: Boolean;
begin
  if IsUpdate then
    SaveStringToFile(ExpandConstant('{param:UPDATEREADY|}'), 'ok', False);
  Result := True;
end;

// exe свободен: программа закрыта (и второе окно тоже). Проверяем до замены файлов —
// если остановиться посреди копирования, прежние файлы уже не вернуть.
function ExeFree(Path: String): Boolean;
var
  F: TFileStream;
begin
  Result := not FileExists(Path);
  if Result then Exit;
  try
    F := TFileStream.Create(Path, fmOpenReadWrite or fmShareExclusive);
    F.Free;
    Result := True;
  except
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  H: THandle;
  I: Integer;
begin
  Result := '';
  if not IsUpdate then Exit;
  H := OpenProcess(SYNCHRONIZE, False, StrToIntDef(ExpandConstant('{param:UPDATEPID|0}'), 0));
  if H <> 0 then begin
    ProgramClosed := WaitForSingleObject(H, 60000) = 0;
    CloseHandle(H);
  end else
    ProgramClosed := True;
  if ProgramClosed then
    for I := 1 to 60 do begin
      if ExeFree(ExpandConstant('{app}\{#AppExe}')) then Exit;
      Sleep(500);
    end;
  Result := 'Программа не закрылась, файлы не изменены.';
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then Installed := True;
end;

// установка не удалась — открыть прежнюю версию, она покажет сообщение
procedure DeinitializeSetup;
var
  Dir: String;
  Code: Integer;
begin
  if IsUpdate and ProgramClosed and not Installed then begin
    Dir := ExpandConstant('{param:DIR|}');
    Exec(AddBackslash(Dir) + '{#AppExe}', '--update-failed', Dir, SW_SHOWNORMAL, ewNoWait, Code);
  end;
end;
