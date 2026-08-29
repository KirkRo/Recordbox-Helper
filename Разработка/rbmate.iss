; Установщик rbmate. Собирается скриптом make_installer.py, руками открывать не нужно.
;
; Ставим для одного пользователя, без прав администратора: PrivilegesRequired=lowest.
; Так нет окна «разрешить внести изменения», а значит нет и повода объяснять
; человеку, почему неизвестная программа просит права администратора.

#define Name       "rbmate"
#define Product    "rbmate — помощник диджея"
#define Publisher  "rbmate"
#define Version    "0.3.0"
#define Site       "https://rbmate.app"

[Setup]
AppId={{8B2F5E14-9C3A-4D77-A1B8-6E0D2F4A9C31}
AppName={#Product}
AppVersion={#Version}
AppVerName={#Product} {#Version}
AppPublisher={#Publisher}
AppPublisherURL={#Site}
VersionInfoVersion={#Version}
VersionInfoCompany={#Publisher}
VersionInfoDescription=Установка {#Product}
VersionInfoCopyright=© 2026 rbmate

; Без прав администратора, в папку пользователя.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\{#Name}
DefaultGroupName={#Name}
DisableProgramGroupPage=yes
; Лицензию показываем до установки: она есть, и прятать её незачем.
LicenseFile=..\Документы\АВТОРСКОЕ ПРАВО.md

OutputDir=..\dist
OutputBaseFilename={#Name}-setup-{#Version}
SetupIconFile=..\rbmate\assets\rbmate.ico
UninstallDisplayIcon={app}\{#Name}.exe
UninstallDisplayName={#Product}

; Сжатие посильнее: папка весит 153 МБ, из них большая часть жмётся хорошо.
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "Создать ярлык на рабочем столе"; \
  GroupDescription: "Дополнительно:"; Flags: unchecked

[Files]
Source: "..\dist\rbmate\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#Name}"; Filename: "{app}\{#Name}.exe"
Name: "{autodesktop}\{#Name}"; Filename: "{app}\{#Name}.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\{#Name}.exe"; Description: "Запустить {#Name}"; \
  Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Настройки и коллекция не удаляются: человек мог ставить заново. Их стирает
; сама программа, кнопкой «забыть всё» в служебной панели.
Type: dirifempty; Name: "{app}"
