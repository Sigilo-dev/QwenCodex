#define AppVersion "0.2.4"
[Setup]
AppId={{267C9A29-3A63-4CDA-A422-50EB480691BC}
AppName=Qwen Local
AppVersion={#AppVersion}
AppPublisher=Sigilo-dev
AppPublisherURL=https://github.com/Sigilo-dev/QwenCodex
DefaultDirName={code:DefaultDirectory}
DefaultGroupName=Qwen Local
DisableDirPage=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=release
OutputBaseFilename=QwenLocal-Setup-{#AppVersion}
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
UninstallDisplayIcon={app}\QwenLocal.exe

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "Crear acceso directo en el escritorio"; Flags: unchecked

[Files]
Source: "dist\QwenLocal\*"; DestDir: "{app}"; Excludes: "LocalWorkspace\*"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "SECURITY.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "Instructions.md"; DestDir: "{app}"; Flags: onlyifdoesntexist
Source: "{code:RuntimeSource}\OllamaRuntime\*"; DestDir: "{app}\OllamaRuntime"; Flags: external onlyifdoesntexist recursesubdirs createallsubdirs skipifsourcedoesntexist uninsneveruninstall; Check: CopyRuntime
Source: "{code:RuntimeSource}\models\*"; DestDir: "{app}\models"; Flags: external onlyifdoesntexist recursesubdirs createallsubdirs skipifsourcedoesntexist uninsneveruninstall; Check: CopyRuntime

[Icons]
Name: "{group}\Qwen Local"; Filename: "{app}\QwenLocal.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\Qwen Local"; Filename: "{app}\QwenLocal.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[InstallDelete]
Type: files; Name: "{app}\_internal\icuuc.dll"
Type: files; Name: "{app}\_internal\ucrtbase.dll"

[Run]
Filename: "{app}\QwenLocal.exe"; Description: "Abrir Qwen Local"; Flags: nowait postinstall skipifsilent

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
  EnginePage := CreateInputDirPage(wpSelectDir, 'Motor local de Ollama',
    'Opcional: copiar el motor y modelo que ya tienes en este equipo',
    'La app incluye Python y PySide6. Puedes copiar OllamaRuntime y models desde una instalación local. No se copian chats ni proyectos. Si omites este paso, usará Ollama en localhost.', False, '');
  EnginePage.Add('Carpeta que contiene OllamaRuntime y models:');
  EnginePage.Values[0] := ExpandConstant('{param:RuntimeSource|E:\QwenCodex}');
  EngineCheck := TNewCheckBox.Create(WizardForm);
  EngineCheck.Parent := EnginePage.Surface;
  EngineCheck.Top := EnginePage.Edits[0].Top + EnginePage.Edits[0].Height + ScaleY(20);
  EngineCheck.Width := EnginePage.SurfaceWidth;
  EngineCheck.Caption := 'Copiar motor y modelo a la carpeta de instalación (aprox. 9 GB)';
  EngineCheck.Checked := FileExists(EnginePage.Values[0] + '\OllamaRuntime\ollama.exe') and DirExists(EnginePage.Values[0] + '\models');
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = EnginePage.ID) and EngineCheck.Checked then begin
    Result := FileExists(EnginePage.Values[0] + '\OllamaRuntime\ollama.exe') and DirExists(EnginePage.Values[0] + '\models');
    if not Result then MsgBox('Selecciona una carpeta que contenga OllamaRuntime\ollama.exe y models o desmarca la copia.', mbError, MB_OK);
  end;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo, MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := MemoDirInfo + NewLine + NewLine + 'Chats, proyectos clonados, memoria y versiones: ' + ExpandConstant('{app}\LocalWorkspace') + NewLine +
    'Estos datos se conservan al desinstalar. El modelo es qwen3.5:9b. No hay funciones de voz.';
end;
