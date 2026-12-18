; Instalador de Liquidación IVA e IIBB (Inno Setup 6: https://jrsoftware.org/isinfo.php).
; Lo compila build_app.ps1 si encuentra ISCC.exe; a mano:
;   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer\LiquidacionIVA.iss
; Sale dist\LiquidacionIVA-Setup.exe: un solo archivo para llevar a otra PC.
;
; Se instala con doble clic y trae desinstalador:
; - por usuario, sin pedir administrador (AppData\Local\Programs\LiquidacionIVA),
; - ícono en el Escritorio con atajo Ctrl+Alt+L y en el menú Inicio,
; - los datos (Documentos\LiquidacionIVA) no se tocan al instalar ni al desinstalar.

#define Nombre "Liquidación IVA e IIBB"
; build_app.ps1 pasa /DVersion= con el número del archivo VERSION.
#ifndef Version
  #define Version "dev"
#endif
#define Exe "LiquidacionIVA.exe"

[Setup]
; AppId fijo: con él una versión nueva se instala encima de la vieja.
AppId={{B2D7C3A1-58E4-4F0B-8A6D-31C9E5F7042A}
AppName={#Nombre}
AppVersion={#Version}
DefaultDirName={localappdata}\Programs\LiquidacionIVA
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=LiquidacionIVA-Setup
SetupIconFile=..\assets\icono.ico
UninstallDisplayIcon={app}\{#Exe}
Compression=lzma2/ultra64
LZMAUseSeparateProcess=yes
LZMADictionarySize=262144
LZMANumFastBytes=273
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; Si la app está abierta, el instalador pide cerrarla.
CloseApplications=yes
; Uno por vez.
SetupMutex=LiquidacionIVA-instalando
WizardStyle=modern
; Que Windows vuelva a leer los íconos al terminar.
ChangesAssociations=yes

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "escritorio"; Description: "Crear un ícono en el Escritorio (atajo Ctrl+Alt+L)"; GroupDescription: "Accesos directos:"

[Files]
Source: "..\dist\LiquidacionIVA\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; Si se cambia el ícono, cambiarle el nombre acá: Windows recuerda el viejo por archivo.
Source: "..\assets\icono.ico"; DestDir: "{app}"; DestName: "calculadora.ico"; Flags: ignoreversion

[InstallDelete]
; Instalación limpia: que no queden archivos de una versión vieja.
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\{#Nombre}"; Filename: "{app}\{#Exe}"; IconFilename: "{app}\calculadora.ico"
Name: "{autodesktop}\{#Nombre}"; Filename: "{app}\{#Exe}"; IconFilename: "{app}\calculadora.ico"; HotKey: ctrl+alt+l; Tasks: escritorio

[Code]
// Cuando se actualiza sola, la app manda /ESPERAR=1 (que termine de cerrarse) y
// /REABRIR=0 si la persona ya la había cerrado: no tiene que volver a abrirse.
function InitializeSetup(): Boolean;
var
  Vueltas: Integer;
begin
  Result := True;
  if ExpandConstant('{param:ESPERAR|0}') = '1' then
    for Vueltas := 1 to 120 do
    begin
      if not CheckForMutexes('Local\LiquidacionIVA-una-sola-ventana') then
        Break;
      Sleep(250);
    end;
end;

function HayQueAbrir(): Boolean;
begin
  Result := ExpandConstant('{param:REABRIR|1}') <> '0';
end;

[Run]
; Sin «skipifsilent»: al actualizar desde la app se vuelve a abrir sola.
Filename: "{app}\{#Exe}"; Description: "Abrir {#Nombre}"; Flags: nowait postinstall; Check: HayQueAbrir
