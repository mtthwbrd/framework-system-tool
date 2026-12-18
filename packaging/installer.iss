; Inno Setup script for Framework System Tool. Needs Inno Setup 6.3 or later.
;
; Normally run by packaging\build_windows.ps1, which builds with PyInstaller
; first and passes the version in:
;
;   iscc /DAppVersion=2.2.0 packaging\installer.iss
;
; Output lands in packaging\output\FrameworkSystemTool-Setup-<version>.exe

#if VER < EncodeVer(6, 3, 0)
  #error Inno Setup 6.3 or later is required (x64compatible architecture identifier)
#endif

; The version lives in framework_system_tool/__init__.py. The build script
; passes it with /DAppVersion; this fallback only applies to a bare iscc run.
#ifndef AppVersion
  #define AppVersion "0.0.0-dev"
#endif

#define AppName        "Framework System Tool"
#define AppPublisher   "Matt Bird"
#define AppURL         "https://mtthwbrd.com"
#define AppExeName     "FrameworkSystemTool.exe"
#define SourceDir      "..\dist\FrameworkSystemTool"
#define WingetId       "FrameworkComputer.framework_tool"

#if !FileExists(AddBackslash(SourcePath) + SourceDir + "\" + AppExeName)
  #error PyInstaller output not found. Run pyinstaller packaging\framework_system_tool.spec first.
#endif

[Setup]
; Double brace: Inno reads a single { as the start of a constant.
AppId={{9C4B1E5A-7F32-4E88-A1D6-2B7C3F9E4A10}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
LicenseFile=..\LICENSE
OutputDir=output
OutputBaseFilename=FrameworkSystemTool-Setup-{#AppVersion}
#if FileExists(AddBackslash(SourcePath) + "app.ico")
SetupIconFile=app.ico
#endif
UninstallDisplayIcon={app}\{#AppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Close a running copy before overwriting its files on upgrade. Closing it
; also runs the app's own shutdown, which restores automatic fan control.
CloseApplications=yes
RestartApplications=no

; The application needs Administrator to reach the embedded controller, so it
; installs per-machine. A per-user install would still prompt on every launch.
PrivilegesRequired=admin

; The EC driver and framework_tool are 64-bit only.
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "installtool"; Description: "Install framework_tool with WinGet if it is not already present"; GroupDescription: "Dependencies:"; Check: NeedsFrameworkTool

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; \
  Description: "Launch {#AppName}"; \
  Flags: nowait postinstall skipifsilent runascurrentuser
; The in-app updater installs silently after the app has closed and passes
; /RELAUNCH=1: start the app again. Other silent installs (winget, scripts)
; do not get an elevated window popping up.
Filename: "{app}\{#AppExeName}"; Flags: nowait runascurrentuser; Check: ShouldRelaunch

[UninstallDelete]
; Settings, logs and recorded history live in %APPDATA%\FrameworkSystemTool
; and are deliberately left in place, so a reinstall keeps them.
Type: filesandordirs; Name: "{app}\_internal\__pycache__"
; Installers staged by the in-app updater.
Type: filesandordirs; Name: "{app}\updates"

[Code]
function ShouldRelaunch(): Boolean;
begin
  Result := WizardSilent() and (ExpandConstant('{param:RELAUNCH|0}') = '1');
end;

function FindInWingetPackages(): Boolean;
var
  FindRec: TFindRec;
  PackagesDir: String;
begin
  Result := False;
  { WinGet's package folder name carries a source hash suffix, so search. }
  PackagesDir := ExpandConstant('{localappdata}\Microsoft\WinGet\Packages');
  if FindFirst(PackagesDir + '\FrameworkComputer.framework_tool*', FindRec) then
  begin
    try
      repeat
        if FileExists(PackagesDir + '\' + FindRec.Name + '\framework_tool.exe') then
        begin
          Result := True;
          Exit;
        end;
      until not FindNext(FindRec);
    finally
      FindClose(FindRec);
    end;
  end;
end;

function NeedsFrameworkTool(): Boolean;
begin
  { PyInstaller 6 onedir puts bundled binaries under _internal. }
  Result := not (
    FileExists(ExpandConstant('{app}\_internal\vendor\framework_tool.exe')) or
    FileExists(ExpandConstant('{localappdata}\Microsoft\WinGet\Links\framework_tool.exe')) or
    FindInWingetPackages());
end;

procedure InstallFrameworkTool();
var
  ResultCode: Integer;
begin
  WizardForm.StatusLabel.Caption := 'Installing framework_tool with WinGet...';
  { Runs in the installing account. For the usual case, an admin user
    elevating their own session, that is the logged-in user and %LOCALAPPDATA%
    matches what the app searches. }
  if not Exec(ExpandConstant('{sys}\cmd.exe'),
      '/c winget install --id {#WingetId} --exact --source winget ' +
      '--accept-source-agreements --accept-package-agreements --silent',
      '', SW_HIDE, ewWaitUntilTerminated, ResultCode) or (ResultCode <> 0) then
  begin
    { Not fatal: the app runs without it and shows a banner pointing at Settings. }
    MsgBox('framework_tool could not be installed automatically (WinGet returned ' +
      IntToStr(ResultCode) + ').' + #13#10#13#10 +
      'Install it yourself from a terminal with:' + #13#10 +
      '    winget install {#WingetId}' + #13#10#13#10 +
      'The app still works without it, but anything reading the embedded ' +
      'controller will be empty until it is installed.',
      mbInformation, MB_OK);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and WizardIsTaskSelected('installtool') and NeedsFrameworkTool() then
    InstallFrameworkTool();
end;
