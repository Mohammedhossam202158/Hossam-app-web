; نص اختياري لصنع مثبّت (Setup.exe) باستخدام برنامج Inno Setup المجاني (غير مُختبَر هنا).
; 1) شغّل build_exe.bat  2) افتح هذا الملف في Inno Setup واضغط Compile.
[Setup]
AppId={{7B4E2C1A-9F3D-4A8E-B52C-1D6E8F0A3C91}
AppName=نظام إدارة ومتابعة المكاتبات والإشارات - سجم القدير
AppVersion=1.0
CloseApplications=yes
RestartApplications=no
DefaultDirName={userpf}\CorrespondenceSystem
DefaultGroupName=سجم القدير
PrivilegesRequired=lowest
OutputBaseFilename=CorrespondenceSystem_Setup
SetupIconFile=app\resources\app.ico
UninstallDisplayIcon={app}\CorrespondenceSystem.exe
Compression=lzma2
SolidCompression=yes

[Files]
Source: "dist\CorrespondenceSystem\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion; Excludes: "data\*,logs\*"

[Icons]
Name: "{autodesktop}\نظام المكاتبات - سجم القدير"; Filename: "{app}\CorrespondenceSystem.exe"; IconFilename: "{app}\CorrespondenceSystem.exe"
Name: "{group}\نظام المكاتبات - سجم القدير"; Filename: "{app}\CorrespondenceSystem.exe"

[Run]
Filename: "{app}\CorrespondenceSystem.exe"; Description: "تشغيل البرنامج الآن"; Flags: nowait postinstall skipifsilent
