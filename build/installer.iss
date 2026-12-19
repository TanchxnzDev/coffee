; Coffee POS — Inno Setup script
; build ด้วย tools\build_release.ps1 (ส่ง AppVersion / SourceDir มาให้) หรือ:
;   ISCC.exe /DAppVersion=1.1.0 /DSourceDir=..\build\release\coffee-pos build\installer.iss
;
; ติดตั้งแบบรายผู้ใช้ที่ %LOCALAPPDATA%\Programs\CoffeePOS (ไม่ต้องสิทธิ์ admin)
; เหตุผล: โปรแกรมเขียน config.ini / logs / backups / รูปสินค้า ข้าง .exe — ใน Program Files เขียนไม่ได้
; อัปเดตทับเวอร์ชันเดิม: ข้อมูลร้าน (config, backups, images, logs, receipts) ไม่ถูกแตะ
; ถอนการติดตั้ง: ลบเฉพาะตัวโปรแกรม ข้อมูลร้านยังอยู่ (ฐานข้อมูลอยู่ใน MySQL ไม่ใช่ที่นี่)

#ifndef AppVersion
  #define AppVersion "1.1.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\build\release\coffee-pos"
#endif
#define AppName "Coffee POS"
#define AppExe "coffee-pos.exe"

[Setup]
AppId={{6F1D2C83-8B1E-4E7B-9C2A-0C0FFEE00001}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=TanchxnzDev
DefaultDirName={localappdata}\Programs\CoffeePOS
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist\installer
OutputBaseFilename=CoffeePOS-Setup-{#AppVersion}
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
MinVersion=10.0
; หน้าจอติดตั้งเป็นภาษาไทยเสมอ (ไม่ถามภาษา ไม่เดาจากภาษา Windows)
ShowLanguageDialog=no
LanguageDetectionMethod=none

[Languages]
Name: "thai"; MessagesFile: "compiler:Languages\Thai.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "สร้างไอคอนบนเดสก์ท็อป"; GroupDescription: "ไอคอน:"

[InstallDelete]
; ลบไลบรารีเวอร์ชันเก่าก่อนวางของใหม่ (กันไฟล์ค้างจากเวอร์ชันก่อน) — ไม่แตะข้อมูลร้าน
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; \
  Excludes: "config.ini,config.ini.broken-*,logs\*,backups\*,receipts\*,exports\*,cache\*,images\*"

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\ถอนการติดตั้ง {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
; ตรวจว่าไลบรารีครบ (ผลอยู่ที่ logs\selfcheck.txt) แล้วเปิดโปรแกรม
Filename: "{app}\{#AppExe}"; Parameters: "--selfcheck"; Flags: runhidden waituntilterminated; \
  StatusMsg: "กำลังตรวจความพร้อมของโปรแกรม..."
Filename: "{app}\{#AppExe}"; Description: "เปิด {#AppName}"; Flags: nowait postinstall skipifsilent
