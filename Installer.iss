#define AppVersion "0.8.5"
[Setup]
AppId={{267C9A29-3A63-4CDA-A422-50EB480691BC}
AppName=Qwen Codex
AppVersion={#AppVersion}
AppPublisher=Sigilo-dev
AppPublisherURL=https://github.com/Sigilo-dev/QwenCodex
DefaultDirName={code:DefaultDirectory}
DefaultGroupName=Qwen Codex
DisableDirPage=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=release
OutputBaseFilename=QwenCodex-Setup-{#AppVersion}
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
RestartApplications=no
UninstallDisplayIcon={app}\QwenCodex.exe

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "dist\QwenCodex\*"; DestDir: "{app}"; Excludes: "LocalWorkspace\*"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "SECURITY.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "RepositoryIntelligence.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "Instructions.md"; DestDir: "{app}"; Flags: onlyifdoesntexist
Source: "{code:RuntimeSource}\OllamaRuntime\*"; DestDir: "{app}\OllamaRuntime"; Flags: external onlyifdoesntexist recursesubdirs createallsubdirs skipifsourcedoesntexist uninsneveruninstall; Check: CopyRuntime
Source: "{code:RuntimeSource}\models\*"; DestDir: "{app}\models"; Flags: external onlyifdoesntexist recursesubdirs createallsubdirs skipifsourcedoesntexist uninsneveruninstall; Check: CopyRuntime

[Icons]
Name: "{group}\Qwen Codex"; Filename: "{app}\QwenCodex.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\Qwen Codex"; Filename: "{app}\QwenCodex.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[InstallDelete]
Type: files; Name: "{app}\_internal\voice\tiny.bin"
Type: files; Name: "{app}\_internal\icuuc.dll"
Type: files; Name: "{app}\_internal\ucrtbase.dll"
Type: files; Name: "{app}\QwenLocal.exe"

[Run]
Filename: "{app}\QwenCodex.exe"; Description: "Launch Qwen Codex"; Flags: nowait postinstall skipifsilent

[Code]
var
  EnginePage: TInputDirWizardPage;
  EngineCheck: TNewCheckBox;

function DefaultDirectory(Param: String): String;
begin
  if DirExists('E:\') then Result := 'E:\QwenLocal'
  else Result := ExpandConstant('{localappdata}\Programs\QwenLocal');
end;

function RuntimeSource(Param: String): String;
begin
  Result := 'E:\QwenCodex';
  if EnginePage <> nil then Result := EnginePage.Values[0];
end;

function CopyRuntime: Boolean;
begin
  Result := False;
  if EngineCheck <> nil then
    Result := EngineCheck.Checked and (CompareText(RuntimeSource(''), ExpandConstant('{app}')) <> 0);
end;

procedure InitializeWizard;
begin
  EnginePage := CreateInputDirPage(wpSelectDir, 'Local Ollama engine',
    'Optional: copy the engine and model already available on this computer',
    'The app includes Python and PySide6. You can copy OllamaRuntime and models from a local installation. Chats and cloned repositories are not copied. If skipped, Ollama on localhost will be used.', False, '');
  EnginePage.Add('Folder containing OllamaRuntime and models:');
  EnginePage.Values[0] := ExpandConstant('{param:RuntimeSource|E:\QwenCodex}');
  EngineCheck := TNewCheckBox.Create(WizardForm);
  EngineCheck.Parent := EnginePage.Surface;
  EngineCheck.Top := EnginePage.Edits[0].Top + EnginePage.Edits[0].Height + ScaleY(20);
  EngineCheck.Width := EnginePage.SurfaceWidth;
  EngineCheck.Caption := 'Copy the engine and model into the installation folder (about 9 GB)';
  EngineCheck.Checked := FileExists(EnginePage.Values[0] + '\OllamaRuntime\ollama.exe') and DirExists(EnginePage.Values[0] + '\models');
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = EnginePage.ID) and EngineCheck.Checked then begin
    Result := FileExists(EnginePage.Values[0] + '\OllamaRuntime\ollama.exe') and DirExists(EnginePage.Values[0] + '\models');
    if not Result then MsgBox('Choose a folder containing OllamaRuntime\ollama.exe and models, or uncheck copying.', mbError, MB_OK);
  end;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo, MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := MemoDirInfo + NewLine + NewLine + 'Chats, cloned repositories, memory, and versions: ' + ExpandConstant('{app}\LocalWorkspace') + NewLine +
    'These files remain after uninstall. The model is qwencodex-deepseek:q5_k_m. Dictation uses Whisper Small locally on CPU.';
end;
