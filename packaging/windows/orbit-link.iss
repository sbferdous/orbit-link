; Orbit Link for Windows 10 and 11: the Inno Setup installer. Built by CI (windows.yml, release.yml):
;   iscc /DVersion=0.1.7 /DApp=path\to\the\folder\bundle.py\made packaging\windows\orbit-link.iss
; Installs for everyone (Program Files), starts quietly at sign-in, lets the phone in on private networks only,
; and on uninstall stops the app and puts the lid setting back if Caffeine Mode had changed it.
#ifndef Version
  #define Version "0.0.0"
#endif
#ifndef App
  #define App "..\..\dist\windows"
#endif

[Setup]
AppId={{6F1B8C2A-9D4E-4F7A-B3C1-0A5E2D7F9B14}
AppName=Orbit Link
AppVersion={#Version}
AppPublisher=sbferdous
AppPublisherURL=https://github.com/sbferdous/orbit-link
DefaultDirName={autopf}\Orbit Link
DefaultGroupName=Orbit Link
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\bin\OrbitLink.exe
OutputDir=..\..\dist
OutputBaseFilename=OrbitLink-Setup-{#Version}
SetupIconFile=..\..\engine\assets\app.ico
LicenseFile=..\..\LICENSE
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
MinVersion=10.0.17763
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no

[Files]
Source: "{#App}\*"; DestDir: "{app}"; Excludes: "orbit_camera.dll"; Flags: ignoreversion recursesubdirs createallsubdirs
; the camera video calls can pick; a call that has it open keeps the old one until the next restart
Source: "{#App}\camera\orbit_camera.dll"; DestDir: "{app}\camera"; Flags: ignoreversion regserver restartreplace uninsrestartdelete

[InstallDelete]
; what an older version left behind: files that are gone in this one must not linger
Type: files; Name: "{app}\OrbitLink.exe"
Type: filesandordirs; Name: "{app}\desktop"
Type: filesandordirs; Name: "{app}\lib"
Type: filesandordirs; Name: "{app}\bin"

[UninstallDelete]
; Python's own cache files
Type: filesandordirs; Name: "{app}\desktop"
Type: filesandordirs; Name: "{app}\lib"

[Icons]
; the app id lets Windows show Orbit Link's notifications under its own name
Name: "{group}\Orbit Link"; Filename: "{app}\bin\OrbitLink.exe"; AppUserModelID: "io.github.sbferdous.OrbitLink"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Orbit Link"; \
  ValueData: """{app}\bin\OrbitLink.exe"" --service"; Flags: uninsdeletevalue

[Run]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Orbit Link"""; Flags: runhidden
; both programs that listen (the engine carries the PC's screen). Closed on public networks, said out loud so that Windows
; doesn't put up its own alarming question; Orbit Link explains and offers to make a home network private
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""Orbit Link"" dir=in action=allow program=""{app}\bin\OrbitLink.exe"" profile=private,domain enable=yes"; Flags: runhidden
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""Orbit Link"" dir=in action=allow program=""{app}\bin\orbit-engine.exe"" profile=private,domain enable=yes"; Flags: runhidden
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""Orbit Link"" dir=in action=block program=""{app}\bin\OrbitLink.exe"" profile=public enable=yes"; Flags: runhidden
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""Orbit Link"" dir=in action=block program=""{app}\bin\orbit-engine.exe"" profile=public enable=yes"; Flags: runhidden
; a first run nobody sees: Windows' virus scan of the new files happens here, not while someone waits for the window
Filename: "{app}\bin\OrbitLink.exe"; Parameters: "-I ""{app}\desktop\orbit.py"" --selftest"; StatusMsg: "Getting ready for the first start…"; Flags: runhidden
Filename: "{app}\bin\OrbitLink.exe"; Description: "Start Orbit Link"; Flags: nowait postinstall skipifsilent runasoriginaluser

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM OrbitLink.exe /IM orbit-engine.exe"; Flags: runhidden; RunOnceId: "stop"
Filename: "{app}\bin\orbit-engine.exe"; Parameters: "--restore"; Flags: runhidden waituntilterminated; RunOnceId: "restore"
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Orbit Link"""; Flags: runhidden; RunOnceId: "firewall"

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  R: Integer;
begin
  { an update: stop the running one, so its files can be replaced }
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM OrbitLink.exe /IM orbit-engine.exe', '', SW_HIDE, ewWaitUntilTerminated, R);
  Result := '';
end;
