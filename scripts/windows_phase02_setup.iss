#ifndef PilotFiles
  #error The verified private Windows bundle is required.
#endif
#ifndef PilotIcon
  #error The approved private launcher icon is required.
#endif
#ifndef EditionName
  #define EditionName "COUNTER Mobile Private"
#endif
#ifndef EditionVersion
  #define EditionVersion "1.0.0-rc9"
#endif
#ifndef EditionMutex
  #define EditionMutex "COUNTER-037-Private"
#endif
#ifndef DefaultInstallDir
  #define DefaultInstallDir "{autopf}\COUNTER-Private"
#endif
#ifndef OutputBase
  #define OutputBase "COUNTER-Mobile-Private-Setup-x64"
#endif

[Setup]
AppId={{78AAB6A0-CF3D-472B-AB11-006A92C03703}
AppName={#EditionName}
AppVersion={#EditionVersion}
VersionInfoVersion=1.0.0.9
AppPublisher=COUNTER-037
DefaultDirName={#DefaultInstallDir}
DefaultGroupName={#EditionName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
AppMutex=Local\{#EditionMutex}
OutputBaseFilename={#OutputBase}
SetupIconFile={#PilotIcon}
UninstallDisplayIcon={app}\COUNTER-Mobile-Private.exe
Compression=lzma2/fast
SolidCompression=yes
CloseApplications=yes
RestartApplications=no

[Files]
Source: "{#PilotFiles}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#EditionName}"; Filename: "{app}\COUNTER-Mobile-Private.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\{#EditionName}"; Filename: "{app}\COUNTER-Mobile-Private.exe"; WorkingDir: "{app}"

[Run]
Filename: "{app}\COUNTER-Mobile-Private.exe"; Description: "Open {#EditionName}"; Flags: postinstall nowait skipifsilent runasoriginaluser

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if CheckForMutexes('Local\{#EditionMutex}') then
    Result := 'Close the private Billing Studio normally and wait for its draft and synchronization worker to finish. Setup has not replaced application files. Retry after both processes exit.';
end;
