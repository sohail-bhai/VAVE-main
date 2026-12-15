; VAVE desktop installer (Inno Setup 6).
;
; Build the app first:
;     build.bat
; That leaves dist\VAVE\VAVE.exe. Then compile this script:
;     "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" build\installer.iss
; and the installer appears in build\output\VAVE-Setup.exe.
;
; The installer does not touch config.json, data\ or credentials: those are the
; user's, and an upgrade must not replace them.
;
; Offline speech (Whisper) and Piper speech are not in this base installer;
; they ship in the optional VAVE-Voice-Pack.zip (scripts\build_voice_pack.py).
; Extract its voice_pack folder beside VAVE.exe to enable them.

#define AppName "VAVE"
#define AppVersion "1.8.0"
#define AppExe "VAVE.exe"

[Setup]
; Per-user install (owner-approved): no UAC prompt, and a standard user
; can install. {autopf} then resolves to %LOCALAPPDATA%\Programs.
PrivilegesRequired=lowest
AppId={{6B0F3C2A-6B4E-4B7C-9A2E-2F0E6C6D9B21}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=VAVE
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputDir=output
OutputBaseFilename=VAVE-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\{#AppExe}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
; Runtime state ends up inside the bundle whenever the app is run from
; dist\VAVE - the release runbook verifies the bundle before compiling this,
; and that verification writes config.json, data\ and logs\. It must never
; ship: config.json can carry credentials, and data\ holds the user's notes
; and database. Walkthroughs are re-added below because data\* excludes it.
Source: "..\dist\VAVE\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; Excludes: "config.json,config.local.json,data\*,logs\*,assets\screenshots\*"
Source: "..\data\walkthroughs.json"; DestDir: "{app}\_internal\data"; Flags: ignoreversion
Source: "..\assets\icon.ico"; DestDir: "{app}\assets"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\VAVE doctor"; Filename: "{app}\{#AppExe}"; Parameters: "--doctor"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent
