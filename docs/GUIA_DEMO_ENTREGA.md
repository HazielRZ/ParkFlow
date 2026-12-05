# Guión de Demostración para Entrega de Proyecto — ParkFlow

> **Duración estimada:** 6 minutos  
> **Objetivo:** Demostrar de punta a punta todos los requisitos del ERS (`RF-01` a `RF-06`, `RNF-01`, `RNF-02`, `RNF-05`, `RNF-07`, `INT-SW-01`, `OT-01`) en una presentación en vivo.

---

## Preparación Antes de Presentar

### Opción A — Demo Inmediata Frontend (Recomendada si no hay Docker en el equipo de exposición)
1. Abrir terminal en la raíz del proyecto:
   ```bash
   cd client-app
   npm install
   npm run dev
   ```
2. Abrir `http://localhost:5173` en el navegador (idealmente en vista móvil `390×844` o ventana normal; funciona perfectamente en ambos y soporta Light/Dark Mode).

### Opción B — Stack Completo (Docker Compose)
1. En la raíz del proyecto:
   ```bash
   docker compose up --build
   ```
2. Verificar que `http://localhost:8000/health` responde `{"status": "ok"}` y abrir `http://localhost:5173` (el pill superior mostrará **En vivo** en verde).

---

## Guión Cronometrado (6 Minutos)

### Minuto 0:00 – 1:00 | Consulta de Disponibilidad y Turno/Campus (`RF-01`, `RF-02`)
1. Mostrar la pantalla principal de **ParkFlow** con identidad TecNM (`#1B396A`), el **turno detectado automáticamente** en el encabezado (`Turno: Matutino` o `Vespertino`) y el selector **Campus 1 / Campus 2**.
2. Cambiar entre **Campus 1** (`C1 • Norte`, `C1 • Sur`, `C1 • Edif. L`) y **Campus 2** (`C2 • Central`) para evidenciar el filtrado dinámico por campus (`RF-02`).
3. Volver a **C1 • Norte**, tocar una zona en el mapa esquemático (ej. *Pasillo Oeste*) para ver el croquis cenital con autos SVG, cajones `Libre`, `En maniobra` y `Ocupado`.
4. Tocar el botón **"Escuchar"** para demostrar la lectura por voz en español (`es-MX`).
5. Tocar **"Solicitar espacio y guiar (15 min)"** para mostrar la reserva temporal con temporizador regresivo y ruta paso a paso desde la caseta.

### Minuto 1:00 – 2:00 | Telemetría en Tiempo Real y Alertas de Saturación (`RF-04`, `INT-SW-01`)
1. Tocar el pill **`Demo`** (arriba a la derecha) para abrir el **Bottom Sheet** de controles:
   - Activar **"Simulador CV en vivo (INT-SW-01)"** para ver cómo los cajones transitan automáticamente por `Libre → En maniobra → Ocupado`.
   - Activar **"Modo técnico (YOLO / IoU)"** para mostrar la telemetría de confianza e IoU por cajón en el croquis.
   - Seleccionar **`≥90%`** y luego **`100%`** en **Simular saturación**: mostrar el banner automático **`ESTACIONAMIENTO CASI LLENO`** / **`ESTACIONAMIENTO LLENO`** con el botón de recomendación alterna hacia otro lote/zona disponible.
   - Restaurar a **`Normal`** y cambiar perfil a **`Personal ITM`** para mostrar cómo se desbloquea `C1 • Edif. L` (restringido para estudiantes).

### Minuto 2:00 – 3:30 | Seguridad Institucional, RBAC y Bloqueo a Alumnos (`RNF-02`)
1. Abrir **Operativo** (ícono de escudo en el header o barra flotante).
2. Probar primero un correo externo (ej. `usuario@gmail.com`) para demostrar el rechazo **`HTTP 422`** por dominio no institucional (solo `@morelia.tecnm.mx`).
3. Iniciar sesión con el acceso rápido **`Estudiante`** (`estudiante@morelia.tecnm.mx`) y recorrer **Control manual**, **Reportes (RF-05)** y **Polígonos**: demostrar el bloqueo **`HTTP 403 Forbidden`** para que alumnos o personal general no puedan ver/descargar reportes ni modificar cajones.
4. Cerrar sesión e iniciar con **`Vigilancia`** (`vigilancia@morelia.tecnm.mx`): mostrar que tiene acceso a **Control manual** y **Reportes (RF-05)**, pero recibe **`HTTP 403`** en **Polígonos (RF-06)**.

### Minuto 3:30 – 4:30 | Analítica Histórica y Exportación Real PDF/CSV (`RF-05`)
1. Con sesión de **Vigilancia** o **Admin / PO**, entrar a la pestaña **Reportes (RF-05)**.
2. Cambiar filtros de **Campus** y **Turno** (`Matutino` / `Vespertino`) para observar la actualización de hora pico, estancia promedio y rotación vehicular.
3. Hacer clic en **"Descargar PDF Ejecutivo"** y **"Exportar Datos CSV"**, mostrando ambos archivos descargados listos para abrir.
4. Cambiar a sesión **`Admin / PO`** (`admin@morelia.tecnm.mx`) y mostrar la pestaña **Matriz RBAC**.

### Minuto 4:30 – 5:15 | Sobrescritura Manual con Lock y Barreras (`RF-03`, `INT-HW-02`)
1. En la pestaña **Control manual (RF-03)**, elegir un cajón de `C1 • Norte`, seleccionar estado **`Obras`**, escribir un motivo y pulsar **"Forzar estado con Lock"**.
2. Regresar brevemente al croquis de `C1 • Norte` (o verificar la bitácora) para mostrar que el estado manual prevalece sobre la cámara; luego probar **`+ Pulso ENTRADA`** en **Barreras físicas (INT-HW-02)** y revisar la **Bitácora de auditoría en sesión**.

### Minuto 5:15 – 6:00 | Calibración Interactiva de Polígonos (`RF-06`) y Evidencia IA (`RNF-07`, `OT-01`)
1. Ir a la pestaña **Polígonos (RF-06)**:
   - Mostrar los 12 cajones calibrados sobre el lienzo `1280×720`.
   - Pulsar **"Dibujar nuevo cajón"**, marcar 4 puntos sobre el lienzo y pulsar **"Completar"**.
   - Ajustar `IoU Libre` / `IoU Ocupado` y pulsar **"Aplicar Hot-Reload (PF-28)"** para mostrar el resumen de recarga (`+1 agregados`).
   - Opcional: pulsar **"Exportar JSON"** para descargar `polygons_itm_campus1.json`.
2. Cerrar mostrando el reporte de precisión en [`cv-service/reports/rnf07_accuracy_report.md`](../cv-service/reports/rnf07_accuracy_report.md) (**97.50%** día / **93.33%** noche-lluvia) y la imagen [`cv-service/reports/rnf07_confusion_matrix.png`](../cv-service/reports/rnf07_confusion_matrix.png), destacando el cumplimiento de privacidad `OT-01` (cero detección de rostros o peatones y procesamiento 100% en RAM).

---

## Plan B de Contingencia

- Si el equipo donde se presenta **no tiene Internet**, las fuentes Google Fonts tienen fallback automático a `-apple-system, BlinkMacSystemFont, sans-serif` y toda la lógica de demo (reportes PDF/CSV, autenticación RBAC demo, simulador CV y editor de polígonos) funciona **100% offline**.
- Si se requiere servir el paquete compilado sin servidor de desarrollo:
  ```bash
  cd client-app
  npm run build
  npm run preview
  ```
