; Solo datos en ProgramData. Los binarios de Program Files conservan la ACL del sistema.
; Mantener el flujo oficial de instalador/desinstalador, usando nuestra seccion local.
!addincludedir "${BUILD_RESOURCES_DIR}\..\node_modules\app-builder-lib\templates\nsis"
!cd "${BUILD_RESOURCES_DIR}"

!macro customInit
  StrCpy $INSTDIR "$PROGRAMFILES64\FuturoConstrucciones"
!macroend

!macro customInstall
  !ifndef FUTURO_SHARED_INSTALL_SECTION
    !error "No se cargo la seccion que conserva instalaciones por usuario."
  !endif
  SetShellVarContext all
  nsExec::ExecToStack '"$INSTDIR\resources\backend\runtime\futuro-backend\futuro-backend.exe" --pre-update --target-version "${VERSION}" --data-dir "$APPDATA\FuturoConstrucciones"'
  Pop $0
  Pop $1
  ${If} $0 != 0
    MessageBox MB_ICONSTOP "No se pudo crear el respaldo previo. Cerrá la app en todas las cuentas y reintentá.$\r$\n$1"
    Abort
  ${EndIf}
  CreateDirectory "$APPDATA\FuturoConstrucciones"
  nsExec::ExecToStack '"$SYSDIR\icacls.exe" "$APPDATA\FuturoConstrucciones" /grant *S-1-5-32-545:(OI)(CI)M /T /C'
  Pop $0
  Pop $1
  ${If} $0 != 0
    MessageBox MB_ICONSTOP "No se pudieron autorizar los datos compartidos. No se modificaron los permisos de Program Files."
    Abort
  ${EndIf}
  nsExec::ExecToStack '"$INSTDIR\resources\backend\runtime\futuro-backend\futuro-backend.exe" --prepare-data "$INSTDIR\resources\seed" --data-dir "$APPDATA\FuturoConstrucciones"'
  Pop $0
  Pop $1
  ${If} $0 != 0
    MessageBox MB_ICONSTOP "No se pudo preparar la base compartida. Las bases anteriores se conservaron. Cerrá la app en todas las cuentas y reintentá.$\r$\n$1"
    Abort
  ${EndIf}
!macroend
