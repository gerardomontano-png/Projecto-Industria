# [BACKEND][MVP] Estados y errores del WebSocket de inferencia

**Depende de:** el ciclo de vida de M07 (OMC-62) y `stream_runner.py`.

## Alcance

Definir y emitir desde el backend los estados de la sesión de inferencia: `connecting`, `active`, `stopped`, `disconnected` y `error`. Las respuestas deben seguir un contrato estructurado y consumible por cualquier cliente.

## Resumen

El WebSocket de inferencia ya emitía mensajes (bienvenida, errores, cierres), pero no como una máquina de estados con nombres estables. Un cliente tenía que interpretar campos como `connected: true/false` y el texto de `description` para saber qué pasaba. Esta tarea fija un contrato explícito de cinco estados y traduce lo que el stream y M07 ya producen a esos estados, sin cambiar el ciclo de vida.

## Los cinco estados

```
connecting ──▶ active ──▶ stopped        (el servidor terminó de forma ordenada)
     │           │
     │           └──────▶ disconnected   (el cliente cerró la conexión)
     └──────────────────▶ error          (un fallo; recuperable o no)
```

| Estado | Cuándo se emite | Qué significa para el cliente |
|---|---|---|
| `connecting` | Al abrir la conexión, antes de reservar la cámara | La sesión se está preparando |
| `active` | Tras reservar la cámara, al empezar a transmitir | Operación normal; llegan frames |
| `stopped` | El servidor terminó la sesión de forma ordenada | La sesión se liberó; se puede reconectar |
| `disconnected` | El cliente cerró su lado | El servidor registró la salida y liberó |
| `error` | Ocurrió un fallo | Ver `code` y `recoverable` |

## Forma de los mensajes

Todos los mensajes llevan un campo `type` para que el cliente distinga un cambio de estado de un error sin mirar nada más.

**Cambio de estado** (`type: "state"`):

```json
{"type": "state", "state": "connecting", "description": "Preparando la sesión de inferencia.", "camera_id": "0", "client_id": "..."}
```

El mensaje `active` conserva, además, los campos que M07 ya enviaba (`connected`, `started_by`, `lifecycle_state`, `client_id`), para no romper a los clientes que ya los consumen.

**Error** (`type: "error"`):

```json
{"type": "error", "state": "error", "code": "CAMERA_BUSY", "description": "...", "recoverable": true, "camera_id": "0"}
```

Cada error lleva tres cosas que pide el criterio: un **código estable** (sobre el que un cliente puede ramificar), una **descripción** legible, y si la condición es **recuperable** (puede desaparecer en un reintento) o no.

## Qué es recuperable

| Código | Recuperable | Por qué |
|---|---|---|
| `CAMERA_BUSY` | Sí | Otra conexión usa la cámara; reintentar cuando se libere |
| `CAMERA_MISMATCH` | Sí | La sesión usa otra cámara; reintentar con la correcta |
| `CAMERA_UNAVAILABLE` | Sí | La cámara no abrió; puede volver |
| `CAMERA_READ_ERROR` | Sí | Error de lectura puntual |
| `CAMERA_STALLED` | Sí | La cámara se estancó; puede reconectarse |
| `STREAM_ERROR` | No | Error interno de procesamiento; no se asume recuperable |

Un código desconocido se trata como **no recuperable** por defecto, que es el lado seguro.

## Cierre ordenado vs error

Esta es la distinción clave del contrato. Las causas que M07 produce se clasifican en dos grupos:

- **Cierre ordenado → `stopped`:** `SESSION_STOPPED`, `CLIENT_DISCONNECTED`, `SERVICE_SHUTDOWN`, `SERVICE_SHUTTING_DOWN`, `CAMERA_NO_FRAMES`, `STREAM_CLOSED`. No son fallos: la sesión terminó como se esperaba (un operador la detuvo, el servicio se apaga, la cámara dejó de dar frames). El cliente recibe `stopped`, y la sesión queda liberada y el servicio listo para otra conexión.
- **Fallo → `error`:** el resto. El cliente recibe un `error` con su código y recuperabilidad.

Así, "la cámara dejó de dar frames" se comunica como un fin normal (`stopped`), no como un error, lo cual es correcto para un proceso que simplemente terminó.

## Compatibilidad con M07 (OMC-62)

El contrato **no cambia** el ciclo de vida de M07:

- Los códigos de cierre WebSocket se conservan exactamente (1000 para cierre normal, 1008 para política, 1001 para apagado, 1011 para error).
- Las causas internas (`SESSION_STOPPED`, `CAMERA_BUSY`, ...) siguen siendo las de M07; esta tarea solo las **traduce** a los cinco estados observables.
- Una desconexión o cierre normal libera la sesión con `manager.release()`, igual que antes, dejando el servicio disponible. El estado `stopped`/`disconnected` es la vista que el cliente recibe de ese mismo cierre ordenado.
- El mensaje `active` conserva los campos de la bienvenida de M07.

## Pruebas

Sin frontend ni cámara física: un WebSocket falso captura los mensajes y un doble del gestor fuerza cada desenlace.

```powershell
cd backend
python -m pytest tests/test_stream_states.py -v
```

| Criterio | Pruebas |
|---|---|
| Estado inicial al abrir | `test_emite_connecting_al_abrir_y_active_al_reservar` |
| Cambios de estado por el mismo WebSocket | `test_*` (todas verifican mensajes por el socket) |
| Errores con código, descripción y recuperable | `test_mensaje_de_error_...`, `test_recuperabilidad_de_cada_error`, `test_camara_ocupada_...`, `test_fallo_de_inferencia_...` |
| Cierre normal libera la sesión y deja el servicio listo | `test_desconexion_del_cliente_...`, `test_sesion_detenida_emite_stopped_y_libera` |
| Validado sin frontend ni cámara | toda la suite (WebSocket y gestor falsos) |
| Compatible con M07 | `test_el_estado_active_conserva_los_campos_de_m07`, `test_los_codigos_de_cierre_de_m07_se_conservan` |

Se comprobó que las pruebas detectan los fallos reales: si todo error se marcara recuperable, si un cierre ordenado se clasificara como error, o si no se emitiera el estado inicial, las pruebas correspondientes fallan.

## Demostración reproducible

```powershell
cd backend
python scripts/demo_estados.py
```

Simula cuatro escenarios de una sesión de inferencia y muestra la secuencia de estados que recibe el cliente en cada uno: una sesión normal que el cliente cierra (`connecting → active → disconnected`), una sesión que un operador detiene (`→ stopped`), una cámara ocupada (`→ error` recuperable) y un fallo de inferencia (`→ error` no recuperable). No necesita cámara ni modelo.

## Limitaciones y pendientes

- **El contrato es de observación.** Define los estados que el backend emite; no agrega control desde el cliente (p. ej. que el cliente pida pausar). Eso sería otra tarea.
- **`active` se emite una vez.** El contrato marca el inicio de la transmisión; no reemite `active` por cada frame (los frames van en mensajes binarios aparte).
- **Compatibilidad hacia atrás.** El mensaje `active` conserva los campos viejos de M07; si en el futuro se retiran, hay que coordinar con el frontend.

## Archivos

| Archivo | Contenido |
|---|---|
| `app/services/stream_states.py` | El contrato: estados, mensajes, clasificación y recuperabilidad |
| `app/services/stream_runner.py` | Emite los estados en los puntos del ciclo de vida |
| `tests/test_stream_states.py` | Pruebas del contrato |
| `scripts/demo_estados.py` | Demostración reproducible |
| `docs/BACKEND-estados-websocket.md` | Este documento |
