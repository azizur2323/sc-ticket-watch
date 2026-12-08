; Inno Setup script - builds installer_output\SCTicketWatch_Setup.exe
; Run build_exe.bat FIRST (it creates the dist\SCTicketWatch folder this installer packs).
[Setup]
AppName=SC Ticket Watch
AppVersion=1.0.0
AppPublisher=SC Ticket Watch
DefaultDirName={autopf}\SC Ticket Watch
DefaultGroupName=SC Ticket Watch
OutputDir=installer_output
OutputBaseFilename=SCTicketWatch_Setup
SetupIconFile=assets\icon.ico
UninstallDisplayIcon={app}\SCTicketWatch.exe
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "startup"; Description: "Start SC Ticket Watch when Windows starts"; GroupDescription: "Options:"; Flags: unchecked

[Files]
Source: "dist\SCTicketWatch\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\SC Ticket Watch"; Filename: "{app}\SCTicketWatch.exe"
Name: "{autodesktop}\SC Ticket Watch"; Filename: "{app}\SCTicketWatch.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "SCTicketWatch"; ValueData: """{app}\SCTicketWatch.exe"" --minimized"; Tasks: startup; Flags: uninsdeletevalue

[Run]
Filename: "{app}\SCTicketWatch.exe"; Description: "Launch SC Ticket Watch"; Flags: nowait postinstall skipifsilent
