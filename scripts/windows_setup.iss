#ifndef EditionName
  #define EditionName "COUNTER-037"
  #define EditionAppId "65138D51-7FE8-4B0B-B369-638530822039"
  #define EditionMutex "COUNTER-037-Public"
  #define EditionAumid "COUNTER-037.GSTBillingStudio"
  #define EditionSlug "COUNTER-037"
#endif
#ifndef EditionVersion
  #define EditionVersion "1.0.0-rc9"
#endif
#ifndef DefaultInstallDir
  #define DefaultInstallDir "{autopf}\" + EditionName
#endif

[Setup]
AppId={{{#EditionAppId}}
AppName={#EditionName}
AppVersion={#EditionVersion}
AppVerName={#EditionName} {#EditionVersion}
AppPublisher=COUNTER-037
DefaultDirName={#DefaultInstallDir}
DefaultGroupName={#EditionName}
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19045
DisableDirPage=no
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\COUNTER-037.exe
SetupIconFile={#SetupIcon}
VersionInfoVersion=1.0.0.9
VersionInfoDescription=COUNTER-037 local-first GST billing studio
OutputBaseFilename={#EditionSlug}-Setup-{#EditionVersion}-x64
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
DisableWelcomePage=no
AppMutex=Local\{#EditionMutex}
CloseApplications=no
RestartApplications=no

[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "{#AppFiles}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#EditionName}"; Filename: "{app}\COUNTER-037.exe"; WorkingDir: "{app}"; IconFilename: "{app}\_internal\counter-mark.ico"; AppUserModelID: "{#EditionAumid}"
Name: "{autodesktop}\{#EditionName}"; Filename: "{app}\COUNTER-037.exe"; WorkingDir: "{app}"; IconFilename: "{app}\_internal\counter-mark.ico"; AppUserModelID: "{#EditionAumid}"; Tasks: desktopicon

#ifndef Personalized
[InstallDelete]
Type: files; Name: "{group}\COUNTER-037 Release Candidate.lnk"
Type: files; Name: "{autoprograms}\COUNTER-037 Release Candidate\COUNTER-037 Release Candidate.lnk"; Check: LegacyStartMenu
Type: files; Name: "{autodesktop}\COUNTER-037 Release Candidate.lnk"; Check: LegacyDesktop

#endif

[UninstallDelete]
Type: files; Name: "{app}\store-mode.txt"

[Run]
Filename: "{app}\COUNTER-037.exe"; Description: "Open {#EditionName}"; Flags: postinstall nowait skipifsilent runasoriginaluser; Check: StoreReady

[Code]
const
  StoreKey = 'Software\COUNTER-037\Public';
  ProductionKey = 'Software\COUNTER-037\Production';
  PrivateKey = 'Software\COUNTER-037\PersonalizedProduction';
  LegacyCandidateKey = 'Software\COUNTER-037\ReleaseCandidate';
  Fresh = 0;
  Reconnect = 1;
  Restore = 2;
var
  ModePage: TInputOptionWizardPage;
  DataPage, BackupPage: TInputDirWizardPage;
  SavedDirectory, CandidateDirectory, LegacyCandidateDirectory, ProductionDirectory, PrivateDirectory, DefaultDirectory: String;
  DataFolder: String;
  Ready, Production, NeedsRecovery, RequestedRecovery: Boolean;

function PointsToApp(LinkPath: String): Boolean;
var
  Shell, Shortcut: Variant;
begin
  Result := False;
  LinkPath := ExpandConstant(LinkPath);
  if not FileExists(LinkPath) then Exit;
  try
    Shell := CreateOleObject('WScript.Shell');
    Shortcut := Shell.CreateShortcut(LinkPath);
    Result := CompareText(Shortcut.TargetPath, ExpandConstant('{app}\COUNTER-037.exe')) = 0;
  except
    Log('Could not verify the previous shortcut target. The shortcut was retained.');
  end;
end;

function LegacyStartMenu: Boolean;
begin
  Result := PointsToApp('{autoprograms}\COUNTER-037 Release Candidate\COUNTER-037 Release Candidate.lnk');
end;

function LegacyDesktop: Boolean;
begin
  Result := PointsToApp('{autodesktop}\COUNTER-037 Release Candidate.lnk');
end;

function StoreReady: Boolean;
begin
  Result := Ready;
end;

function Overlap(Left, Right: String): Boolean;
begin
  Result := False;
  if (Left = '') or (Right = '') then Exit;
  Left := AddBackslash(Lowercase(ExpandFileName(Left)));
  Right := AddBackslash(Lowercase(ExpandFileName(Right)));
  Result := (Pos(Left, Right) = 1) or (Pos(Right, Left) = 1);
end;

function Operation: String;
begin
  case ModePage.SelectedValueIndex of
    Reconnect: Result := 'reconnect';
    Restore: Result := 'restore';
  else
    Result := 'fresh';
  end;
end;

procedure InitializeWizard;
var
  RequestedMode, FolderBase: String;
  Suffix: Integer;
begin
  RegQueryStringValue(HKCU64, StoreKey, 'DataDirectory', CandidateDirectory);
  RegQueryStringValue(HKCU64, LegacyCandidateKey, 'DataDirectory', LegacyCandidateDirectory);
  RegQueryStringValue(HKCU64, ProductionKey, 'DataDirectory', ProductionDirectory);
  RegQueryStringValue(HKCU64, PrivateKey, 'DataDirectory', PrivateDirectory);
#ifdef Personalized
  Production := True;
  SavedDirectory := PrivateDirectory;
#else
  Production := ExpandConstant('{param:BUSINESS|}') = '1';
  if Production then
    SavedDirectory := ProductionDirectory
  else
    SavedDirectory := CandidateDirectory;
#endif
  FolderBase := ExpandConstant('{localappdata}\{#EditionName}\Public Data');
  if Production then
    FolderBase := ExpandConstant('{localappdata}\{#EditionName}\COUNTER-037 Data');
  NeedsRecovery := (SavedDirectory <> '') and
    not FileExists(AddBackslash(SavedDirectory) + 'Store\counter.sqlite3');
  RequestedRecovery := ExpandConstant('{param:STOREMODE|}') <> '';
  DefaultDirectory := FolderBase;
  Suffix := 1;
  while DirExists(DefaultDirectory) or FileExists(DefaultDirectory) or
      Overlap(DefaultDirectory, CandidateDirectory) or Overlap(DefaultDirectory, LegacyCandidateDirectory) or Overlap(DefaultDirectory, ProductionDirectory) or Overlap(DefaultDirectory, PrivateDirectory) do begin
    Suffix := Suffix + 1;
    if Suffix > 100 then begin
      DefaultDirectory := '';
      Break;
    end;
    DefaultDirectory := FolderBase + ' ' + IntToStr(Suffix);
  end;
  ModePage := CreateInputOptionPage(wpSelectDir, 'Installation options',
    'Choose how to open Billing Studio.',
    'Choose how to continue. Existing data and backups stay in their original folders.',
    True, False);
  ModePage.Add('Fresh installation');
  ModePage.Add('Reconnect existing business data');
  ModePage.Add('Restore from backup');
  DataPage := CreateInputDirPage(ModePage.ID, 'Data location', 'Choose the data folder.',
    'For a fresh installation or a restore, choose a new or empty folder on a fixed local drive.',
    False, '');
  DataPage.Add('Data folder:');
  BackupPage := CreateInputDirPage(DataPage.ID, 'Verified backup',
    'Choose a verified backup for this workspace.',
    'Select the folder containing manifest.json and counter.sqlite3. Setup restores a separate copy.',
    False, '');
  BackupPage.Add('Backup folder:');
  RequestedMode := Lowercase(ExpandConstant('{param:STOREMODE|}'));
  ModePage.SelectedValueIndex := Fresh;
  if (RequestedMode = 'restore') then
    ModePage.SelectedValueIndex := Restore
  else if (RequestedMode = 'reconnect') or
      ((RequestedMode = '') and (SavedDirectory <> '') and
       FileExists(AddBackslash(SavedDirectory) + 'Store\counter.sqlite3')) then
    ModePage.SelectedValueIndex := Reconnect;
  if ModePage.SelectedValueIndex = Reconnect then
    DataPage.Values[0] := SavedDirectory
  else
    DataPage.Values[0] := DefaultDirectory;
  if ExpandConstant('{param:DATADIR|}') <> '' then
    DataPage.Values[0] := ExpandConstant('{param:DATADIR|}');
  BackupPage.Values[0] := ExpandConstant('{param:BACKUPDIR|}');
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = DataPage.ID) and not (NeedsRecovery or RequestedRecovery) and
     FileExists(AddBackslash(DataPage.Values[0]) + 'Store\counter.sqlite3') then
    ModePage.SelectedValueIndex := Reconnect;
  if (CurPageID = ModePage.ID) and (ExpandConstant('{param:DATADIR|}') = '') then begin
    if (ModePage.SelectedValueIndex = Reconnect) and (DataPage.Values[0] = DefaultDirectory) then
      DataPage.Values[0] := SavedDirectory
    else if (ModePage.SelectedValueIndex <> Reconnect) and
        ((DataPage.Values[0] = SavedDirectory) or (DataPage.Values[0] = '')) then
      DataPage.Values[0] := DefaultDirectory;
  end;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  if PageID = ModePage.ID then
    Result := not (NeedsRecovery or RequestedRecovery)
  else
    Result := (PageID = BackupPage.ID) and (ModePage.SelectedValueIndex <> Restore);
end;

function DirectoryEmpty(Directory: String): Boolean;
var
  FindRec: TFindRec;
begin
  Result := True;
  if FindFirst(AddBackslash(Directory) + '*', FindRec) then begin
    try
      repeat
        if (FindRec.Name <> '.') and (FindRec.Name <> '..') then begin
          Result := False;
          Exit;
        end;
      until not FindNext(FindRec);
    finally
      FindClose(FindRec);
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  AppFiles, Executable, RequestedMode, UpgradeCommand: String;
  Status: Integer;
begin
  Result := '';
  if CheckForMutexes('Local\{#EditionMutex}') then begin
    Result := 'Close Billing Studio normally and wait for the billing worker to finish before retrying Setup.';
    Exit;
  end;
  if not (FileExists(ExpandConstant('{sys}\MSVCP140.dll')) and
          FileExists(ExpandConstant('{sys}\MSVCP140_1.dll')) and
          FileExists(ExpandConstant('{sys}\MSVCP140_2.dll')) and
          FileExists(ExpandConstant('{sys}\VCRUNTIME140.dll')) and
          FileExists(ExpandConstant('{sys}\VCRUNTIME140_1.dll'))) then begin
    Result := 'Install the Microsoft Visual C++ v14 Redistributable (x64) from Microsoft, then run Setup again.';
    Exit;
  end;
  RequestedMode := Lowercase(ExpandConstant('{param:STOREMODE|}'));
  if (RequestedMode <> '') and (RequestedMode <> 'fresh') and
     (RequestedMode <> 'restore') and (RequestedMode <> 'reconnect') then begin
    Result := 'Choose Fresh installation, Reconnect existing business data, or Restore from backup.';
    Exit;
  end;
  AppFiles := ExpandConstant('{app}');
  DataFolder := Trim(DataPage.Values[0]);
  if (DataFolder = '') or (Pos('"', DataFolder) <> 0) or
     Overlap(AppFiles, DataFolder) or Overlap(AppFiles, CandidateDirectory) or Overlap(AppFiles, LegacyCandidateDirectory) or
     Overlap(AppFiles, ProductionDirectory) or Overlap(AppFiles, PrivateDirectory) then begin
    Result := 'Choose a data folder separate from the installation directory and the registered stores.';
    Exit;
  end;
  DataFolder := RemoveBackslashUnlessRoot(ExpandFileName(DataFolder));
  if (ModePage.SelectedValueIndex = Reconnect) and
      not FileExists(AddBackslash(DataFolder) + 'Store\counter.sqlite3') then begin
    Result := 'That database is missing. Choose a different data folder, Fresh installation, or Restore from backup.';
    Exit;
  end;
  if (ModePage.SelectedValueIndex <> Reconnect) and
      (Overlap(DataFolder, CandidateDirectory) or Overlap(DataFolder, LegacyCandidateDirectory) or Overlap(DataFolder, ProductionDirectory) or Overlap(DataFolder, PrivateDirectory) or
       FileExists(DataFolder) or not DirectoryEmpty(DataFolder)) then begin
    Result := 'Choose a separate new or empty folder for fresh or restored data.';
    Exit;
  end;
  if (ModePage.SelectedValueIndex = Restore) and
      ((Trim(BackupPage.Values[0]) = '') or (Pos('"', BackupPage.Values[0]) <> 0) or
       not FileExists(AddBackslash(BackupPage.Values[0]) + 'manifest.json') or
       Overlap(AppFiles, BackupPage.Values[0]) or Overlap(DataFolder, BackupPage.Values[0])) then begin
    Result := 'Select a backup with a manifest in a separate folder.';
    Exit;
  end;

  Executable := AddBackslash(AppFiles) + 'COUNTER-037.exe';
  if (SavedDirectory <> '') and FileExists(AddBackslash(SavedDirectory) + 'Store\counter.sqlite3') and
      FileExists(Executable) then begin
    UpgradeCommand := '--prepare-upgrade';
    if Production then UpgradeCommand := UpgradeCommand + ' --production';
    if (not ExecAsOriginalUser(Executable, UpgradeCommand, AppFiles, SW_HIDE, ewWaitUntilTerminated, Status)) or
       (Status <> 0) then
      Result := 'Setup could not verify a recovery backup. The existing installation has been left in place.';
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Status: Integer;
  Arguments, ErrorPath: String;
  Details: AnsiString;
begin
  if CurStep = ssPostInstall then begin
    ErrorPath := ExpandConstant('{tmp}\store-error.txt');
    Arguments := '--install-data "' + DataFolder + '" --install-mode ' + Operation +
      ' --install-error "' + ErrorPath + '"';
    if Production then Arguments := Arguments + ' --production';
    if ModePage.SelectedValueIndex = Restore then
      Arguments := Arguments + ' --backup-folder "' + RemoveBackslashUnlessRoot(ExpandFileName(Trim(BackupPage.Values[0]))) + '"';
    Ready := ExecAsOriginalUser(ExpandConstant('{app}\COUNTER-037.exe'), Arguments,
      ExpandConstant('{app}'), SW_HIDE, ewWaitUntilTerminated, Status) and (Status = 0);
    if Ready then begin
      if Production then
        Ready := SaveStringToFile(ExpandConstant('{app}\store-mode.txt'), 'production', False)
      else
        Ready := SaveStringToFile(ExpandConstant('{app}\store-mode.txt'), 'candidate', False);
    end;
    if not Ready then begin
      if not LoadStringFromFile(ErrorPath, Details) then
        Details := 'Check the selected data folder and backup permissions.';
      RaiseException('Store setup failed. The previous data registration has been retained.' + #13#10 + String(Details));
    end;
  end;
end;
