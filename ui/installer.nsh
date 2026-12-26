; Custom NSIS Hooks for AntigravityFlow
; Registers instant Windows Registry HKCU Run entry and removes slow Startup-folder shortcuts.

!macro customInit
  ; Ensure background Python daemon releases any lingering locks before upgrade/uninstall runs
  nsExec::Exec 'taskkill /IM "AntigravityFlowDaemon.exe" /T /F'
!macroend

!macro customCheckAppRunning
  ; Always stop Electron FIRST so its 10s daemon supervisor cannot respawn AntigravityFlowDaemon.exe
  ; right before un.atomicRMDir / installApplicationFiles overwrites _internal & AntigravityFlowDaemon.exe!
  !insertmacro _CHECK_APP_RUNNING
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
