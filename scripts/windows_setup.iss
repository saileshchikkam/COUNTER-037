[Setup]
AppId={{65138D51-7FE8-4B0B-B369-638530822039}
AppName=COUNTER-037 Release Candidate
AppVersion=0.9.0-rc1
AppVerName=COUNTER-037 0.9.0-rc1
AppPublisher=COUNTER-037
DefaultDirName={autopf}\COUNTER-037 Release Candidate
DefaultGroupName=COUNTER-037 Release Candidate
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19045
DisableDirPage=no
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\COUNTER-037.exe
SetupIconFile={#SetupIcon}
VersionInfoVersion=0.9.0.1
VersionInfoDescription=COUNTER-037 private Windows release candidate
OutputBaseFilename=COUNTER-037-Setup-v0.9.0-rc1-x64
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
AppMutex=Local\COUNTER-037-ReleaseCandidate
CloseApplications=no
RestartApplications=no

[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "{#AppFiles}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\COUNTER-037 Release Candidate"; Filename: "{app}\COUNTER-037.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\COUNTER-037 Release Candidate"; Filename: "{app}\COUNTER-037.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\COUNTER-037.exe"; Description: "Open COUNTER-037 Release Candidate"; Flags: postinstall nowait skipifsilent runasoriginaluser; Check: StoreReady

[Code]
const
  StoreKey = 'Software\COUNTER-037\ReleaseCandidate';
  UninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{65138D51-7FE8-4B0B-B369-638530822039}_is1';
var
  DataPage: TInputDirWizardPage;
  SavedDirectory: String;
  Configured: Boolean;
  Ready: Boolean;

function StoreReady: Boolean;
begin
  Result := Ready;
end;

procedure InitializeWizard;
var
  SelectedDirectory: String;
begin
  Configured := RegQueryStringValue(HKCU64, StoreKey, 'DataDirectory', SavedDirectory);
  DataPage := CreateInputDirPage(wpSelectDir, 'Business data location',
    'Choose a dedicated local folder for the release-candidate test store.',
    'Keep the active database on a fixed local drive. Data stays here after uninstall. ' +
    'Use Data Vault to back up to a separate drive. Production issuance is disabled.', False, '');
  DataPage.Add('Data folder:');
  if Configured then begin
    DataPage.Values[0] := SavedDirectory;
    DataPage.Edits[0].Enabled := False;
    DataPage.Buttons[0].Enabled := False;
    DataPage.SubCaptionLabel.Caption := 'Setup will reconnect the existing test store and verify a recovery backup.';
  end else begin
    SelectedDirectory := ExpandConstant('{param:DATADIR|{localappdata}\COUNTER-037\Release Candidate Data}');
    DataPage.Values[0] := SelectedDirectory;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  AppFiles, DataFolder, PreviousApp, Executable: String;
  Status: Integer;
begin
  Result := '';
  AppFiles := AddBackslash(ExpandConstant('{app}'));
  DataFolder := AddBackslash(ExpandFileName(Trim(DataPage.Values[0])));
  if (Trim(DataPage.Values[0]) = '') or (Pos('"', DataPage.Values[0]) <> 0) or
     (Pos(Lowercase(AppFiles), Lowercase(DataFolder)) = 1) or
     (Pos(Lowercase(DataFolder), Lowercase(AppFiles)) = 1) then begin
    Result := 'Choose a data folder separate from the installation directory.';
    Exit;
  end;
  if Configured and not FileExists(DataFolder + 'Store\counter.sqlite3') then begin
    Result := 'The existing test database is missing. Reconnect it or recover a verified backup before reinstalling.';
    Exit;
  end;
  if RegQueryStringValue(HKA64, UninstallKey, 'InstallLocation', PreviousApp) and (PreviousApp <> '') then
    PreviousApp := AddBackslash(PreviousApp)
  else
    PreviousApp := AppFiles;
  Executable := PreviousApp + 'COUNTER-037.exe';
  if Configured and FileExists(Executable) then begin
    if (not ExecAsOriginalUser(Executable, '--prepare-upgrade', PreviousApp, SW_HIDE, ewWaitUntilTerminated, Status)) or
       (Status <> 0) then
      Result := 'Setup could not verify a recovery backup. The existing installation has been left in place.';
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Status: Integer;
begin
  if CurStep = ssPostInstall then begin
    Ready := ExecAsOriginalUser(ExpandConstant('{app}\COUNTER-037.exe'),
      '--setup-store "' + ExpandFileName(Trim(DataPage.Values[0])) + '"', ExpandConstant('{app}'),
      SW_HIDE, ewWaitUntilTerminated, Status) and (Status = 0);
    if not Ready then
      RaiseException('Store setup failed. Check that the selected data folder is empty or a compatible test store, then rerun Setup. Existing business data was retained.');
  end;
end;
