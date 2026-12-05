# Arquitectura y Manual Técnico — ParkFlow

> **Estándar:** `RNF-05` (Arquitectura Modular en 3 Capas) • `INT-SW-01` • `INT-COM-01` • `RNF-02` • `OT-01`  
> **Licencia:** PolyForm Noncommercial License 1.0.0

---

## 1. Arquitectura Modular en 3 Capas (`RNF-05`)

ParkFlow separa estrictamente la inferencia visual, el orquestador de negocio y la interfaz de usuario para garantizar mantenibilidad, reemplazo independiente de componentes y seguridad de red:

```mermaid
graph TD
    subgraph Sources ["Fuentes de Video"]
        Cam1["Cámara IP RTSP / .mp4 / Sintético"]
    end

    subgraph CVService ["Capa 1: /cv-service (Python · YOLO · OpenCV · Shapely)"]
        FG["VideoSourceReader (Solo RAM - OT-01)"]
        YOLO["YoloVehicleDetector (car, motorcycle, bus, truck)"]
        IOU["PolygonIoUEvaluator (Shapely IoU)"]
        FSM["SlotTemporalStateMachine (Histéresis)"]
        PUB["AsyncDeltaPublisher (HTTP Debounce)"]
        CTRL["CalibrationControlServer (:8100)"]

        FG --> YOLO --> IOU --> FSM --> PUB
    end

    subgraph Contracts ["/contracts (Single Source of Truth)"]
        JS["inference-state.schema.json"]
        OA["cv-backend / aforo / calibracion-poligonos YAML"]
    end

    subgraph Backend ["Capa 2: /api-backend (FastAPI · JWT · RBAC · WebSocket)"]
        ING["POST /api/v1/inference/states"]
        VAL["InferenceSchemaValidator (Draft 2020-12)"]
        PSS["ParkingStateService (Locks RF-03 · Latencia RNF-01)"]
        SAT["saturacion.py (≥90% / 100% RF-04)"]
        ANA["AnalyticsService (PDF/CSV RF-05)"]
        AUTH["Auth & RBAC (7 roles RNF-02)"]
        WS["ConnectionManager (Broadcast paralelo)"]
        DB[("PostgreSQL 16")]

        ING --> VAL --> PSS
        PSS --> SAT
        PSS --> WS
        PSS --> DB
    end

    subgraph ClientApp ["Capa 3: /client-app (React 18 · Vite · PWA)"]
        WSClient["useParkingSocket (Auto-backoff)"]
        Views["Exploración 3 Niveles + Guiado 15 min"]
        Rep["AnalyticsReportsView (PDF/CSV)"]
        Op["AdminOperationsView (RBAC + RF-03 + RF-06)"]

        WSClient --> Views
    end

    Cam1 --> FG
    PUB -- "HTTP POST INT-SW-01" --> ING
    Contracts -. "Validación en frontera" .-> VAL
    WS -- "WS /ws/parking-states · /ws/campus/*" --> WSClient
    Op -- "PUT /api/calibracion/poligonos" --> Backend
    Backend -- "PUT /calibracion/poligonos (cv-ingestion-net)" --> CTRL
```

---

## 2. Máquina de Estados Temporal por Cajón (`INT-SW-01`)

Para evitar fluctuaciones por peatones o sombras momentáneas, el estado de cada polígono transita mediante histéresis temporal en `/cv-service/src/state_machine/temporal_fsm.py`:

```mermaid
stateDiagram-v2
    [*] --> Libre
    Libre --> EnManiobra : "IoU >= 0.20 (presencia parcial)"
    EnManiobra --> Ocupado : "IoU >= 0.50 durante T_occupied y min_frames"
    EnManiobra --> Libre : "IoU < 0.20 durante T_free y min_frames"
    Ocupado --> EnManiobra : "IoU < 0.50 (vehículo saliendo)"
    Ocupado --> Libre : "Transición confirmada tras liberación"
```

Además, desde `/api-backend` (`RF-03`), un operador (`Administrador` o `Vigilancia`) puede activar un **Lock Manual** (`Reservado`, `Obras`, `Emergencia`, `Ocupado`, `Libre`) que ignora temporalmente las actualizaciones de `/cv-service` hasta ser liberado explícitamente.

---

## 3. Flujo de Datos End-to-End y Recarga en Caliente (`PF-28`)

```mermaid
sequenceDiagram
    autonumber
    participant Admin as Administrador (client-app)
    participant API as api-backend (:8000)
    participant CV as cv-service (:8100)
    participant PWA as Conductores / Paneles LED (WS)

    Note over CV,PWA: Flujo normal de telemetría en tiempo real
    CV->>API: POST /api/v1/inference/states (deltas INT-SW-01)
    API->>API: Valida JSON Schema + calcula saturación RF-04
    API-->>CV: 202 Accepted (latency_ms)
    API->>PWA: WS parking_state_updated (< 3 s)

    Note over Admin,PWA: Flujo de calibración sin cortar stream (RF-06 / PF-28)
    Admin->>API: PUT /api/calibracion/poligonos (Bearer JWT)
    API->>API: Verifica rol Administrador (RNF-02)
    API->>CV: PUT /calibracion/poligonos (X-ParkFlow-Token)
    CV->>CV: Valida geometría (área > 0) y reemplaza polígonos entre frames
    CV-->>API: 200 ResumenRecarga (+agregados, -eliminados, ~modificados)
    API->>PWA: WS calibration_updated
```

---

## 4. Contratos Declarativos (`/contracts`)

| Archivo | Propósito |
| :--- | :--- |
| [`contracts/json-schema/inference-state.schema.json`](../contracts/json-schema/inference-state.schema.json) | Esquema JSON Draft 2020-12 de `ParkFlowPolygonInferencePayload` (`INT-SW-01`). |
| [`contracts/openapi/cv-backend-spec.yaml`](../contracts/openapi/cv-backend-spec.yaml) | Especificación OpenAPI 3.0.3 de `POST /api/v1/inference/states` (`202`, `400`, `401`, `422`). |
| [`contracts/openapi/aforo-realtime-spec.yaml`](../contracts/openapi/aforo-realtime-spec.yaml) | Snapshot REST público (`Cache-Control: no-store`) y canales WebSocket por campus y zona (`INT-COM-01`). |
| [`contracts/openapi/calibracion-poligonos-spec.yaml`](../contracts/openapi/calibracion-poligonos-spec.yaml) | Calibración y recarga en caliente de polígonos sin detener el stream (`RF-06` / `PF-28`). |

---

## 5. Modelo de Datos Relacional (`docs/schema.sql`)

La base de datos PostgreSQL está definida mediante migraciones Alembic (`2470abf75164` y `92020a218810`) y exportada en [`docs/schema.sql`](schema.sql):

- `campuses`: Catálogo institucional (`ITM-CAMPUS1`, `ITM-CAMPUS2`).
- `roles` y `users`: 7 roles RBAC (`Administrador`, `Vigilancia`, `Estudiante`, `Tech Lead`, `DevOps/QA`, `Desarrollador`, `Invitado`) con índice único case-insensitive sobre `email`.
- `zones` y `parking_spots`: Geometría JSONB validada con `CHECK (jsonb_array_length(polygon) >= 3)` y clave única `polygon_key`.
- `occupancy_history`: Histórico por turno (`Matutino`, `Vespertino`, `Nocturno`), estado (`Libre`, `Ocupado`, `En maniobra`), `confidence`, `iou_ratio` y origen (`auto`/`manual`).
- `audit_log`: Bitácora inmutable de accesos, rechazos `403`, sobrescrituras manuales y cambios de estado.

---

## 6. Seguridad RBAC (`RNF-02`) y Privacidad (`OT-01`)

1. **Autenticación Institucional:** `POST /api/auth/login` rechaza con **HTTP 422** cualquier correo fuera de `@morelia.tecnm.mx` y con **HTTP 401** credenciales inválidas, auditando ambos intentos.
2. **Mínimo Privilegio (RBAC):**
   - `Administrador`: Calibración de polígonos (`RF-06`), umbrales IoU (`PF-16`), control manual (`RF-03`) y reportes analíticos (`RF-05`).
   - `Vigilancia`: Registro manual, sobrescritura con lock (`RF-03`) y reportes analíticos/exportación PDF/CSV (`RF-05`); recibe **HTTP 403** en calibración.
   - `Estudiante` / `Invitado`: Consulta pública de aforo y guiado (`HTTP 403` en control manual, reportes/descargas y calibración).
3. **Privacidad por Diseño (`OT-01`):**
   - `/cv-service` filtra estrictamente detecciones a clases vehiculares (`car=2`, `motorcycle=3`, `bus=5`, `truck=7` en COCO), excluyendo `person=0`.
   - Ningún frame de cámara se guarda en disco duro (procesamiento 100% en memoria RAM).
   - En `/client-app`, la carga de un frame de referencia en el editor de polígonos utiliza `URL.createObjectURL` local en el navegador sin subir ni almacenar imágenes.
