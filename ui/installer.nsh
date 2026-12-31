; Custom NSIS Hooks for AntigravityFlow
; Registers instant Windows Registry HKCU Run entry and removes slow Startup-folder shortcuts.

!macro customInit
  ; Force strict current-user install path under %LOCALAPPDATA%\Programs\AntigravityFlow (no system-wide install)
  !ifndef BUILD_UNINSTALLER
    ${StdUtils.GetParameter} $R0 "D" ""
    ${if} $perUserInstallationFolder == ""
    ${andIf} $R0 == ""
      StrCpy $INSTDIR "$LocalAppData\Programs\${PRODUCT_FILENAME}"
    ${endif}
  !endif
  ; Ensure background Python daemon releases any lingering locks before upgrade/uninstall runs
  nsExec::Exec 'taskkill /IM "AntigravityFlowDaemon.exe" /T /F'
!macroend

!macro customCheckAppRunning
  ; electron-builder v26's FIND_PROCESS references $IsPowerShellAvailable, which CHECK_APP_RUNNING
  ; only initializes in its non-custom branch; initialize it here so makensis -WX succeeds.
  !ifmacrodef IS_POWERSHELL_AVAILABLE
    !insertmacro IS_POWERSHELL_AVAILABLE
  !endif
  ; Always close/kill AntigravityFlow.exe (UI) FIRST so its 10s daemon supervisor cannot
  ; respawn AntigravityFlowDaemon.exe right before file extraction overwrites _internal & EXE!
  !insertmacro FIND_PROCESS "${APP_EXECUTABLE_FILENAME}" $R0
  ${if} $R0 == 0
    ${if} ${isUpdated}
      Sleep 600
    ${else}
      MessageBox MB_OKCANCEL|MB_ICONEXCLAMATION "$(appRunning)" /SD IDOK IDOK +2
      Quit
    ${endIf}
    DetailPrint `Closing running "${PRODUCT_NAME}"...`
    nsExec::Exec `"$SYSDIR\cmd.exe" /c taskkill /im "${APP_EXECUTABLE_FILENAME}" /fi "USERNAME eq %USERNAME%"`
    Sleep 400
    !insertmacro FIND_PROCESS "${APP_EXECUTABLE_FILENAME}" $R0
    ${if} $R0 == 0
      Sleep 800
      nsExec::Exec `"$SYSDIR\cmd.exe" /c taskkill /f /im "${APP_EXECUTABLE_FILENAME}" /T /fi "USERNAME eq %USERNAME%"`
      Sleep 300
    ${endIf}
  ${endIf}

  nsExec::Exec 'taskkill /IM "AntigravityFlowDaemon.exe" /T /F'
  Sleep 350
  nsExec::Exec 'taskkill /IM "AntigravityFlowDaemon.exe" /T /F'
  Sleep 250
!macroend

!macro customInstall
  ; Remove any slow Startup-folder shortcuts or scripts from legacy/manual installs
  Delete "$SMSTARTUP\AntigravityFlow.lnk"
  Delete "$SMSTARTUP\Antigravity Flow.lnk"
  Delete "$SMSTARTUP\AntigravityFlowDaemon.lnk"
  Delete "$SMSTARTUP\AntigravityFlow.vbs"
  Delete "$SMSTARTUP\AntigravityFlow.bat"
  Delete "$SMSTARTUP\run_silent.vbs"

  ; Purge legacy conflicting Run & StartupApproved entries so Task Manager stays clean
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "com.antigravityflow.app"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "electron.app.AntigravityFlow"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "electron.app.antigravity-flow"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "AntigravityFlowDaemon"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run" "com.antigravityflow.app"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run" "electron.app.AntigravityFlow"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run" "AntigravityFlow"

  ; Register unified instant Windows logon startup (Daemon-first HKCU Run + zero-delay Task Scheduler LogonTrigger)
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "AntigravityFlow" '"$INSTDIR\resources\bin\AntigravityFlowDaemon\AntigravityFlowDaemon.exe" --autostart'
  nsExec::Exec '"$INSTDIR\resources\bin\AntigravityFlowDaemon\AntigravityFlowDaemon.exe" autostart-sync'
!macroend

!macro customUnInstall
  nsExec::Exec 'schtasks.exe /Delete /TN "AntigravityFlowStartup" /F'
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "AntigravityFlow"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "com.antigravityflow.app"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "electron.app.AntigravityFlow"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "electron.app.antigravity-flow"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "AntigravityFlowDaemon"
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run" "AntigravityFlow"
  Delete "$SMSTARTUP\AntigravityFlow.lnk"
  Delete "$SMSTARTUP\Antigravity Flow.lnk"
  Delete "$SMSTARTUP\AntigravityFlowDaemon.lnk"
!macroend
