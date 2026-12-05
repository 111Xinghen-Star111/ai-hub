Unicode true
!include "LogicLib.nsh"
!include "MUI2.nsh"
Name "${APP_NAME}"
OutFile "${OUTPUT_EXE}"
RequestExecutionLevel user
InstallDir "$LOCALAPPDATA\Programs\${APP_NAME}"
ShowInstDetails show
ShowUninstDetails show
SetCompressor /SOLID lzma
!define MUI_FINISHPAGE_RUN "$INSTDIR\AIHubDesk.exe"
!define MUI_FINISHPAGE_RUN_TEXT "打开 ${APP_NAME}"
!insertmacro MUI_PAGE_DIRECTORY
!insertmacro MUI_PAGE_INSTFILES
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_LANGUAGE "SimpChinese"
VIProductVersion "${APP_VERSION}.0"
VIAddVersionKey "ProductName" "${APP_NAME}"
VIAddVersionKey "FileDescription" "${APP_NAME} Windows Setup"
VIAddVersionKey "FileVersion" "${APP_VERSION}"
VIAddVersionKey "LegalCopyright" "AI Hub"
Var Stage
Var Previous
Var HadPrevious
Section
  StrCpy $Stage "$INSTDIR.aihub-staging"
  StrCpy $Previous "$INSTDIR.aihub-previous"
  StrCpy $HadPrevious 0
  IfFileExists "$Stage\." problem
  IfFileExists "$Previous\." problem
  IfFileExists "$INSTDIR\." 0 unpack
  IfFileExists "$INSTDIR\.aihub-install.json" 0 checkEmpty
  StrCpy $HadPrevious 1
  Goto unpack
checkEmpty:
  ClearErrors
  RMDir "$INSTDIR"
  IfErrors problem
unpack:
  SetOutPath "$Stage"
  File /r "${PAYLOAD}\*"
  WriteUninstaller "$Stage\Uninstall.exe"
  ExecWait '"$Stage\AIHub.exe" package-verify --destination "$Stage"' $0
  IntCmp $0 0 +2
  Goto problem
  StrCmp $HadPrevious 0 activate
  ExecWait '"$Stage\AIHub.exe" package-verify --destination "$INSTDIR"' $0
  IntCmp $0 0 +2
  Goto problem
  ClearErrors
  Rename "$INSTDIR" "$Previous"
  IfErrors problem
activate:
  SetOutPath "$TEMP"
  ClearErrors
  Rename "$Stage" "$INSTDIR"
  IfErrors rollback
  StrCmp $HadPrevious 0 success
  ExecWait '"$INSTDIR\AIHub.exe" package-clean --destination "$Previous" --target "$INSTDIR"' $0
  IntCmp $0 0 success
  DetailPrint "The verified new installation is active. The previous directory was retained."
success:
  SetErrorLevel 0
  Goto end
rollback:
  StrCmp $HadPrevious 0 problem
  Rename "$Previous" "$INSTDIR"
problem:
  DetailPrint "Setup stopped. Check the installation directory, staged files and running AI Hub processes."
  IfSilent +2
  MessageBox MB_ICONSTOP "安装未完成。请退出 AI Hub，检查安装目录是否为空或包含完整的旧版本。保留的暂存目录可供检查。"
  SetErrorLevel 2
  Abort
end:
SectionEnd
Section "Uninstall"
  IfFileExists "$INSTDIR\.aihub-install.json" 0 unfailed
  ExecWait '"$INSTDIR\AIHub.exe" package-verify --destination "$INSTDIR" --allow-extra' $0
  IntCmp $0 0 +2
  Goto unfailed
  SetOutPath "$TEMP"
  !include "${UNINSTALL_LIST}"
  Delete "$INSTDIR\.aihub-install.json"
  Delete "$INSTDIR\Uninstall.exe"
  RMDir "$INSTDIR"
  SetErrorLevel 0
  Goto unend
unfailed:
  IfSilent +2
  MessageBox MB_ICONSTOP "文件校验失败。请检查安装路径、文件改动和运行中的程序。"
  SetErrorLevel 3
  Abort
unend:
SectionEnd
