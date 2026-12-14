; Instalación global en Program Files, la misma de las versiones anteriores, para actualizar en el lugar.
; Desde la versión 2 la app muestra la web publicada: no prepara ni modifica la base local.
; Los datos anteriores de ProgramData\FuturoConstrucciones quedan intactos como respaldo.
!addincludedir "${BUILD_RESOURCES_DIR}\..\node_modules\app-builder-lib\templates\nsis"
!cd "${BUILD_RESOURCES_DIR}"

!macro customInit
  StrCpy $INSTDIR "$PROGRAMFILES64\FuturoConstrucciones"
!macroend

!macro customInstall
  !ifndef FUTURO_SHARED_INSTALL_SECTION
    !error "No se cargo la seccion que conserva instalaciones por usuario."
  !endif
!macroend
