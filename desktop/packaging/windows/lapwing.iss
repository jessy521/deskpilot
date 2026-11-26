; Inno Setup script: makes output\LapwingSetup-<version>.exe from dist\Lapwing (see build.ps1).
; Installs per user (no admin prompt) to %LOCALAPPDATA%\Programs\Lapwing.

#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{6E2B6F43-4C1D-4E6A-9C55-2F1B0A7D3C91}
AppName=Lapwing
AppVersion={#AppVersion}
AppPublisher=Lapwing
AppComments=Control this PC from your phone: chat with an AI agent, see the screen, take over. End-to-end encrypted.
DefaultDirName={autopf}\Lapwing
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
OutputDir=output
OutputBaseFilename=LapwingSetup-{#AppVersion}
SetupIconFile=lapwing.ico
UninstallDisplayIcon={app}\Lapwing.exe
UninstallDisplayName=Lapwing
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; an x64 build: also runs on Windows on ARM (through emulation)
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; on upgrade, close the running app so its files can be replaced
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: "startup"; Description: "Start Lapwing when I sign in (so my phone can always reach this PC)"
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[InstallDelete]
; an upgrade replaces the whole bundled app, so libraries a new version dropped don't linger
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\panel"

[Files]
Source: "dist\Lapwing\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Lapwing"; Filename: "{app}\Lapwing.exe"
Name: "{autoprograms}\Lapwing Panel"; Filename: "{app}\panel\LapwingPanel.exe"; IconFilename: "{app}\Lapwing.exe"; \
  Comment: "Models and API keys, phones, activity and settings"
Name: "{autodesktop}\Lapwing"; Filename: "{app}\Lapwing.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Lapwing"; \
  ValueData: """{app}\Lapwing.exe"""; Flags: uninsdeletevalue; Tasks: startup

[Run]
Filename: "{app}\Lapwing.exe"; Description: "Start Lapwing now"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; stop the tray app, the agent and its screen process before removing their files
Filename: "{sys}\taskkill.exe"; Parameters: "/f /im Lapwing.exe"; Flags: runhidden; RunOnceId: "StopTray"
Filename: "{sys}\taskkill.exe"; Parameters: "/f /im lapwing-cli.exe"; Flags: runhidden; RunOnceId: "StopAgent"
Filename: "{sys}\taskkill.exe"; Parameters: "/f /im LapwingPanel.exe"; Flags: runhidden; RunOnceId: "StopPanel"
; the lock-screen service (Program Files, admin): asks an administrator only if it's installed
Filename: "{app}\lapwing-cli.exe"; Parameters: "unlock disable"; Flags: runhidden waituntilterminated; \
  RunOnceId: "RemoveUnlock"
; "Start at login" may have been turned on from the tray menu rather than here
Filename: "{sys}\reg.exe"; Parameters: "delete HKCU\Software\Microsoft\Windows\CurrentVersion\Run /v Lapwing /f"; \
  Flags: runhidden; RunOnceId: "RemoveLogin"
; Settings, pairing and the log stay in %USERPROFILE%\.deskpilot (keys in Credential Manager), so a reinstall
; keeps working with the same phone. Delete that folder to remove them too.

[Code]
// Stop a running Lapwing (tray, agent, screen process) before replacing its files on an upgrade.
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /im Lapwing.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /im lapwing-cli.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/f /im LapwingPanel.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Result := '';
end;
