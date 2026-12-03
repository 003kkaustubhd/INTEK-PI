; INTEK-PI Windows NSIS installer hooks (M9)
; Ensures clean removal of the user-level background worker on uninstall,
; while preserving user data & database during upgrades.

!macro NSIS_HOOK_PREUNINSTALL
  ; Stop running sidecar / worker processes cleanly so uninstall never fails on locked binaries
  nsExec::ExecToLog 'taskkill /F /IM intek-pi-worker.exe'
  nsExec::ExecToLog 'taskkill /F /IM intek-pi-backend.exe'
  ; Remove user-level logon entry for the background worker
  DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "INTEK-PI-BackgroundWorker"
  Delete "$APPDATA\com.intek.intekpi\start-worker.vbs"
!macroend
