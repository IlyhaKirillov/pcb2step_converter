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

#define AppName "PCB 2 STEP Converter"
#define AppExe "pcb_step_plus.exe"

[Setup]
; AppId не менять: по нему новая версия ставится поверх старой, а не рядом
AppId={{AB38FFC5-DEB0-4317-A5E3-F5E2CB5B7033}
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
