# [BACKEND][MVP] Contrato de operación observable del modelo YOLO

**Depende de:** E01 (`inference_engine.py`), E02 (`inference_lifecycle.py`), el servicio de inferencia y el registro de modelos existentes.

## Alcance

Validar la integración real del modelo YOLO local con el servicio de inferencia del backend y documentar el contrato de operación observable.

## Resumen

El backend ya tenía las piezas internas: una interfaz de motor (E01), un ciclo de vida con carga única (E02) y un servicio que ejecuta YOLO. Lo que faltaba era **observar** esa integración desde afuera y fijar su contrato: un endpoint de estado, el tiempo de inferencia en las respuestas, errores comprensibles y una validación reproducible. Esta tarea añade esas piezas sin reconstruir el motor y sin tocar la lógica de interfaz (frontend).

Decisión de alcance acordada: se valida el contrato con **dobles de prueba** (automatizable, sin modelo ni hardware) y se deja la validación del **modelo real** en un script reproducible. No se conecta YOLO real al arranque de la aplicación: E02 dejó esa decisión marcada para el líder técnico, y cambiarla no corresponde a esta tarea.

## 1. Carga única y estado de disponibilidad

El modelo se carga una sola vez por proceso. Lo garantiza el ciclo de vida de E02 (`initialize()` protegido por un lock: si ya está cargado, es un no-op, incluso ante llamadas concurrentes). Esta tarea lo comprueba con una prueba que cuenta las cargas reales bajo seis inicializaciones, cinco de ellas concurrentes: `load()` se invoca exactamente una vez.

La disponibilidad se consulta en un endpoint nuevo:

```
GET /inference/status
```

Respuesta (estructura estable):

```json
{
  "service_state": "available",
  "ready": true,
  "last_error": null,
  "default_models": {
    "localization": "yolo26n-localization",
    "classification": "efficientnet-b0-classification",
    "ocr": "paddleocr-es",
    "anomaly": "reference-diff-v1"
  },
  "models": [
    {"id": "yolo26n-localization", "task": "localization", "backend": "ultralytics",
     "default": true, "enabled": true, "available": true, "loaded": false}
  ]
}
```

| Campo | Significado |
|---|---|
| `service_state` | Estado del ciclo de vida: `not_initialized`, `loading`, `available`, `error`, `closed` |
| `ready` | `true` solo cuando el servicio está `available`. Es el booleano simple para un health-check |
| `last_error` | Causa del último fallo de carga, ya limpia de información sensible; `null` si no hubo |
| `default_models` | El modelo por defecto de cada tarea |
| `models` | Cada modelo registrado con su disponibilidad (`available` = su backend está instalado; `loaded` = ya está en memoria) |

El endpoint **no expone la configuración** de los modelos (rutas de pesos, etc.), y nunca se cae: si el ciclo de vida no está disponible, reporta `not_initialized` en vez de fallar.

## 2. Contrato de la inferencia

Los endpoints de inferencia devuelven estructuras estables. El de localización (YOLO) es el central:

```
POST /inference/localization
```

Respuesta:

```json
{
  "task": "localization",
  "model_id": "yolo26n-localization",
  "image_width": 640,
  "image_height": 480,
  "roi": null,
  "roi_points": null,
  "detections": [
    {"class_id": 0, "class_name": "pieza", "confidence": 0.93, "bbox": {"x1": 10.0, "y1": 20.0, "x2": 110.0, "y2": 160.0}}
  ],
  "latency_ms": 18.4
}
```

Cada detección cumple el contrato: `class_id` (entero), `class_name` (texto), `confidence` (en `[0, 1]`) y `bbox` como objeto `{x1, y1, x2, y2}` en píxeles del frame completo, con área (`x2 > x1`, `y2 > y1`).

### El bounding box del contrato es un objeto

La respuesta expone `bbox` como un objeto `{x1, y1, x2, y2}`. YOLO entrega internamente las coordenadas como una lista `[x1, y1, x2, y2]`, pero `InferenceService.localize()` las adapta a ese objeto mediante `image_service.map_bbox()` antes de devolverlas. Ese objeto es el contrato que consumen el esquema, las pruebas y el frontend; la validación de OMC-102 usa ese flujo (`InferenceService.localize()`), no la salida cruda del modelo. El mismo formato aplica a `bbox` dentro de las regiones de anomalía.

## 3. Tiempo de inferencia, sin información sensible

Cada respuesta de inferencia incluye `latency_ms`: el tiempo que tardó la operación, medido con `time.perf_counter()`. Es un número, no arrastra rutas ni identificadores internos.

La protección de información sensible aplica sobre todo a los **mensajes de error**. `scrub_message` (en `app/services/inference_contract.py`) limpia de cualquier mensaje observable: rutas de archivo (Windows y Unix), nombres de archivos de pesos (`.pt`, `.onnx`, `.engine`...) y credenciales dentro de URLs. Conserva el texto explicativo. Así, un error como "no se pudo cargar `C:/modelos/secretos/yolo26n.pt`" se vuelve "no se pudo cargar `<ruta oculta>`", comprensible pero sin filtrar dónde viven los pesos.

## 4. Errores controlados y comprensibles

Un modelo ausente o inválido ya no produce un 500 genérico, sino un error con una forma estable:

```json
{"error": "MODEL_NOT_FOUND", "message": "Modelo no registrado: fantasma", "model_id": "fantasma"}
```

Los códigos son parte del contrato (un cliente puede ramificar sobre ellos sin leer el texto):

| Código | HTTP | Cuándo |
|---|---|---|
| `MODEL_NOT_FOUND` | 404 | El modelo pedido no existe o está deshabilitado |
| `MODEL_UNAVAILABLE` | 503 | El backend del modelo no está instalado o no pudo cargarse |
| `INVALID_INPUT` | 400 | La imagen o los parámetros son inválidos |
| `INFERENCE_FAILED` | 502 | El modelo falló durante la predicción |
| `INTERNAL_ERROR` | 500 | Cualquier otra causa |

El mensaje siempre pasa por `scrub_message` antes de salir.

## 5. Validación: dobles de prueba y modelo real

**Dobles de prueba** (`tests/test_inference_contract.py`): validan todo el contrato sin modelo ni cámara, con un `InferenceService` falso que devuelve detecciones fijas (con el `bbox` en el mismo formato de objeto que entrega `InferenceService.localize()`) o lanza errores a voluntad, y el `SimulatedInferenceEngine` de E01/E02 para la carga única. Cubren el estado, la estructura de la inferencia, el tiempo, los errores y el enmascarado.

**Modelo real** (`scripts/validate_yolo.py`): ejecuta el YOLO real sobre una imagen y comprueba que cada detección cumple el contrato (clase, confianza en rango, bbox con área) y que se registró el tiempo. Es reproducible y no interactivo: si `ultralytics` no está instalado, lo informa y termina con código 0, sin romper una canalización. Cuando el modelo está disponible, valida la integración de verdad.

```powershell
cd backend
python -m pytest tests/test_inference_contract.py -v   # dobles de prueba
python scripts/validate_yolo.py                        # modelo real (si YOLO está instalado)
```

El trabajo previo de E01 y E02 (sus pruebas) sigue intacto: esta tarea no modificó `inference_engine.py` ni `inference_lifecycle.py`.

## 6. Sin lógica de interfaz

Esta tarea es solo backend. No se agregó ni modificó nada del frontend; las respuestas son aditivas (`latency_ms` es un campo nuevo con valor por defecto, el endpoint de estado es nuevo), de modo que lo que el frontend ya consume sigue funcionando.

## Pruebas

| Criterio | Evidencia |
|---|---|
| Carga el modelo una sola vez y reporta disponibilidad | `test_el_ciclo_de_vida_carga_una_sola_vez`, `test_estado_reporta_disponibilidad` |
| Endpoints de estado e inferencia con estructuras estables | `test_estado_*`, `test_localizacion_devuelve_clase_confianza_y_bbox` |
| Modelo ausente o inválido → error controlado y comprensible | `test_modelo_inexistente_...`, `test_backend_no_disponible_...`, `test_fallo_de_inferencia_...` |
| La inferencia devuelve clase, confianza y bbox en el contrato | `test_localizacion_devuelve_clase_confianza_y_bbox` |
| Tiempo de inferencia sin información sensible | `test_la_respuesta_incluye_el_tiempo...`, `test_el_mensaje_de_error_no_expone_...`, `test_scrub_message_*` |
| Pruebas con dobles y validación reproducible del modelo real | toda la suite + `scripts/validate_yolo.py` |

Se comprobó que las pruebas detectan los fallos reales: si `scrub_message` no oculta las rutas, si los errores no se clasifican, o si `ready` fuera siempre verdadero, las pruebas correspondientes fallan.

## Limitaciones y pendientes

- **El arranque usa el motor simulado.** Conectar YOLO real al `lifespan` de arranque es la decisión que E02 dejó para el líder técnico. Este backend valida el modelo real por el servicio de inferencia y el script; no cambia el motor del arranque.
- **`latency_ms` mide el endpoint completo**, incluida la decodificación de la imagen y el ROI, no solo el paso por el modelo. Para separar ambos se necesitaría instrumentar el servicio por dentro.
- **La lista de rutas y nombres sensibles** que `scrub_message` oculta es amplia pero no exhaustiva; cubre los formatos de peso y rutas habituales.

## Archivos

| Archivo | Contenido |
|---|---|
| `app/services/inference_contract.py` | Estado observable, error estable y `scrub_message` |
| `app/services/inference_status.py` | Arma el estado y clasifica errores al contrato |
| `app/api/routers/inference_status.py` | Endpoint `GET /inference/status` |
| `app/api/routers/inference.py` | Añade `latency_ms` y errores de contrato (aditivo) |
| `app/schemas/inference.py` | Añade `latency_ms` a las respuestas (el `bbox` se mantiene como objeto `{x1, y1, x2, y2}`) |
| `app/main.py` | Registra el router de estado |
| `tests/test_inference_contract.py` | Pruebas del contrato con dobles |
| `scripts/validate_yolo.py` | Validación reproducible del modelo real |
| `docs/BACKEND-contrato-inferencia.md` | Este documento |
