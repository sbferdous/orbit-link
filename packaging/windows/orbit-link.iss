; Orbit Link for Windows: the Inno Setup installer. Built by CI (service.yml, release.yml):
;   iscc /DVersion=0.1.7 /DExe=path\to\orbit-link-service.exe packaging\windows\orbit-link.iss
; Installs for everyone (Program Files), starts at sign-in, lets the phone in on private networks only,
; and on uninstall stops the app and puts the lid setting back if Caffeine Mode had changed it.
#ifndef Version
  #define Version "0.0.0"
#endif
#ifndef Exe
  #define Exe "..\..\service\target\release\orbit-link-service.exe"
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
UninstallDisplayIcon={app}\OrbitLink.exe
OutputDir=..\..\dist
OutputBaseFilename=OrbitLink-Setup-{#Version}
SetupIconFile=..\..\service\assets\app.ico
LicenseFile=..\..\LICENSE
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartApplications=no

[Files]
Source: "{#Exe}"; DestDir: "{app}"; DestName: "OrbitLink.exe"; Flags: ignoreversion
; the licence of the font built into the app
Source: "..\..\assets\fonts\OFL-manrope.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; the app id lets Windows show Orbit Link's notifications under its own name
Name: "{group}\Orbit Link"; Filename: "{app}\OrbitLink.exe"; AppUserModelID: "io.github.sbferdous.OrbitLink"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Orbit Link"; \
  ValueData: """{app}\OrbitLink.exe"""; Flags: uninsdeletevalue

[Run]
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Orbit Link"""; Flags: runhidden
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""Orbit Link"" dir=in action=allow program=""{app}\OrbitLink.exe"" profile=private,domain enable=yes"; Flags: runhidden
Filename: "{app}\OrbitLink.exe"; Description: "Start Orbit Link"; Flags: nowait postinstall skipifsilent runasoriginaluser

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM OrbitLink.exe"; Flags: runhidden; RunOnceId: "stop"
Filename: "{app}\OrbitLink.exe"; Parameters: "--restore"; Flags: runhidden waituntilterminated; RunOnceId: "restore"
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Orbit Link"""; Flags: runhidden; RunOnceId: "firewall"
