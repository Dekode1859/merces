#define Publisher "Dekode1859"
#define DataKey "Software\Merces\Desktop"
#define AppUserModelId "Dekode1859.Merces"

[Setup]
AppId={{E0556ABF-9493-4AB8-9E87-F6B044496D0F}
AppName=Merces
AppVersion={#Version}
AppPublisher={#Publisher}
AppPublisherURL=https://github.com/Dekode1859/merces
VersionInfoCompany={#Publisher}
VersionInfoDescription=Merces Windows Setup
VersionInfoVersion={#Version}
DefaultDirName={localappdata}\Programs\Merces
DefaultGroupName=Merces
DisableProgramGroupPage=yes
DisableWelcomePage=no
PrivilegesRequired=lowest
SetupMutex=Dekode1859.Merces.Setup
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
UninstallDisplayIcon={app}\merces.ico
LicenseFile={#Stage}\setup-agreement.txt
OutputBaseFilename=Merces-{#Version}-windows-x64-setup
WizardStyle=modern
SetupIconFile=assets\merces.ico
WizardImageFile=assets\wizard-banner.png
WizardSmallImageFile=assets\merces-mark.png
Compression=lzma2
SolidCompression=yes

[Messages]
WelcomeLabel2=Merces is built by {#Publisher}. Your invoices and settings are stored on this computer.

[Files]
Source: "{#Stage}\MicrosoftEdgeWebview2Setup.exe"; Flags: dontcopy
Source: "{#Stage}\dist\Merces\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Stage}\merces.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Stage}\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Stage}\setup-agreement.txt"; DestDir: "{app}"; DestName: "AGREEMENT.txt"; Flags: ignoreversion

[Registry]
Root: HKCU; Subkey: "{#DataKey}"; ValueType: string; ValueName: "DataDirectory"; ValueData: "{code:DataDirectory}"

[Icons]
Name: "{autoprograms}\Merces"; Filename: "{app}\Merces.exe"; IconFilename: "{app}\merces.ico"; AppUserModelID: "{#AppUserModelId}"
Name: "{autodesktop}\Merces"; Filename: "{app}\Merces.exe"; IconFilename: "{app}\merces.ico"; AppUserModelID: "{#AppUserModelId}"; Tasks: desktopicon

[Tasks]
Name: "customdata"; Description: "Choose a different folder for invoice data"; Flags: unchecked
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Run]
Filename: "{app}\Merces.exe"; Parameters: "--after-setup"; Description: "Launch Merces"; Flags: nowait postinstall skipifsilent
Filename: "{app}\Merces.exe"; Parameters: "--after-setup"; Flags: nowait skipifnotsilent; Check: IsMercesUpdate

[Code]
const
  WebViewKey = 'Software\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  SynchronizeProcess = $00100000;
  ErrorInvalidParameter = 87;
  WaitObject0 = 0;

var
  DefaultData: String;
  DataPage: TInputDirWizardPage;

function OpenProcess(Access: LongWord; InheritHandle: Boolean; ProcessId: LongWord): THandle;
  external 'OpenProcess@kernel32.dll stdcall';
function WaitForSingleObject(Handle: THandle; Milliseconds: LongWord): LongWord;
  external 'WaitForSingleObject@kernel32.dll stdcall';
function CloseHandle(Handle: THandle): Boolean;
  external 'CloseHandle@kernel32.dll stdcall';

function UpdateProcessId: String;
begin
  Result := ExpandConstant('{param:MERCESUPDATEPID}');
end;

function IsMercesUpdate: Boolean;
begin
  Result := UpdateProcessId <> '';
end;

function WaitForMerces: Boolean;
var
  ProcessId: Integer;
  Handle: THandle;
begin
  Result := False;
  ProcessId := StrToIntDef(UpdateProcessId, 0);
  if ProcessId <= 0 then
    Exit;
  Handle := OpenProcess(SynchronizeProcess, False, ProcessId);
  if Handle = 0 then
    Result := DLLGetLastError = ErrorInvalidParameter
  else
  try
    Result := WaitForSingleObject(Handle, 60000) = WaitObject0;
  finally
    CloseHandle(Handle);
  end;
  Result := Result and not CheckForMutexes('Dekode1859.Merces.Running');
end;

procedure InitializeWizard;
begin
  if not RegQueryStringValue(HKCU, '{#DataKey}', 'DataDirectory', DefaultData) then
    DefaultData := ExpandConstant('{localappdata}\Merces\Data');
  DataPage := CreateInputDirPage(wpSelectTasks, 'Merces data folder',
    'Store your invoices, clients, and settings here.',
    'Browse to a location and Setup creates a Merces Data folder there. To reopen an existing workspace, enter its exact folder.',
    True, 'Merces Data');
  DataPage.Add('');
  DataPage.Values[0] := DefaultData;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = DataPage.ID) and not WizardIsTaskSelected('customdata');
end;

function SelectedDataDirectory: String;
begin
  if not IsMercesUpdate and WizardIsTaskSelected('customdata') then
    Result := Trim(DataPage.Values[0])
  else
    Result := DefaultData;
end;

function DataDirectory(Param: String): String;
begin
  Result := RemoveBackslashUnlessRoot(ExpandFileName(SelectedDataDirectory));
end;

function ValidateDataDirectory: String;
var
  Selected, AppPrefix, DataPrefix: String;
begin
  Result := '';
  Selected := SelectedDataDirectory;
  if (Length(Selected) < 4) or (Copy(Selected, 2, 2) <> ':\') then
  begin
    Result := 'Choose a data folder on a local drive.';
    Exit;
  end;
  DataPrefix := Uppercase(AddBackslash(DataDirectory('')));
  AppPrefix := Uppercase(AddBackslash(ExpandFileName(WizardDirValue)));
  if (Pos(AppPrefix, DataPrefix) = 1) or (Pos(DataPrefix, AppPrefix) = 1) then
    Result := 'Choose a data folder separate from the Merces installation folder.';
end;

function NextButtonClick(PageID: Integer): Boolean;
var
  ErrorText: String;
begin
  Result := True;
  if (PageID = DataPage.ID) or
    ((PageID = wpSelectTasks) and not WizardIsTaskSelected('customdata')) then
  begin
    ErrorText := ValidateDataDirectory;
    Result := ErrorText = '';
    if not Result then
    begin
      if PageID = wpSelectTasks then
        ErrorText := ErrorText + ' Select the data folder option to change it.';
      SuppressibleMsgBox(ErrorText, mbError, MB_OK, IDOK);
    end;
  end;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo,
  MemoTypeInfo, MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := MemoDirInfo + NewLine + NewLine + 'Merces data folder:' + NewLine +
    Space + DataDirectory('');
  if MemoTasksInfo <> '' then
    Result := Result + NewLine + NewLine + MemoTasksInfo;
end;

function HasWebViewRuntime(Root: Integer): Boolean;
var
  Version: String;
begin
  Result := RegQueryStringValue(Root, WebViewKey, 'pv', Version) and
    (Version <> '') and (Version <> '0.0.0.0');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  DataDir, Probe: String;
  ExitCode: Integer;
begin
  if IsMercesUpdate then
  begin
    Result := 'Close Merces before installing the update.';
    if not WaitForMerces then
      Exit;
    if not FileExists(AddBackslash(WizardDirValue) + 'Merces.exe') then
    begin
      Result := 'Setup could not find the existing Merces installation.';
      Exit;
    end;
  end;
  Result := ValidateDataDirectory;
  if Result <> '' then
    Exit;

  DataDir := DataDirectory('');
  try
    if not ForceDirectories(DataDir) then
      RaiseException('Could not create data folder');
    Probe := AddBackslash(DataDir) + ExtractFileName(ExpandConstant('{tmp}')) + '.tmp';
    if FileExists(Probe) or not SaveStringToFile(Probe, 'Merces', False) or
      not DeleteFile(Probe) then
      RaiseException('Could not write to data folder');
  except
    Result := 'Merces cannot write to the selected data folder. Choose another folder.';
    Exit;
  end;

  if HasWebViewRuntime(HKLM32) or HasWebViewRuntime(HKCU) then
    Exit;
  ExtractTemporaryFile('MicrosoftEdgeWebview2Setup.exe');
  if not Exec(ExpandConstant('{tmp}\MicrosoftEdgeWebview2Setup.exe'), '/silent /install',
    '', SW_HIDE, ewWaitUntilTerminated, ExitCode) or
    not (HasWebViewRuntime(HKLM32) or HasWebViewRuntime(HKCU)) then
    Result := 'Setup could not install Microsoft Edge WebView2 Runtime. Check your internet connection and run Setup again.';
end;
