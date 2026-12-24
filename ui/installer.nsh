; Custom NSIS Hooks for AntigravityFlow
; Registers instant Windows Registry HKCU Run entry and removes slow Startup-folder shortcuts.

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

  ; Register unified instant Windows Registry startup entry (launches silently in tray)
  WriteRegStr HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "AntigravityFlow" '"$INSTDIR\AntigravityFlow.exe" --hidden'
!macroend

!macro customUnInstall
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
