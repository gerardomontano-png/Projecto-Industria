# Inspección en vivo por producto modelo — PR 3

## Objetivo

Comparar en vivo lo que ve la cámara, dentro de la ROI, contra el producto modelo del programa activo, y decir si **el último producto que pasó** cumple el umbral, sin señal de la línea.

Se construye sobre el motor de similitud (PR 1, `docs/similitud-producto-modelo.md`) y los programas de inspección (PR 2, `docs/programas-inspeccion.md`).

## WebSocket `/ws/similarity-stream`

Mismo protocolo que `/ws/inference-stream`: mensajes de ciclo de vida (`connecting`, `active`, cierres con `stream_state` y `recoverable`), frames binarios `[uint32 BE longitud JSON][JSON][JPEG]` y el mensaje de control `update_roi` para cambiar la ROI sin reconectar.

| Parámetro | Por defecto | Descripción |
|---|---|---|
| `camera_id` | `0` | Cámara |
| `program_id` | — | Programa a usar; sin él, el activo |
| `x1`, `y1`, `x2`, `y2` (o `roi`) | — | ROI inicial en píxeles del frame; sin ella se usa la del programa, y si tampoco tiene, el frame completo |
| `infer_every_n_frames` | 3 | Cada cuántos frames se compara |
| `inference_timeout_s` | 0.5 | Plazo de cada comparación (calcular un vector tarda ~25–60 ms en CPU) |
| `presence_percent` | 15 | Similitud a partir de la cual se considera que hay un producto |

Cada frame comparado agrega al JSON:

```json
"similarity": {
  "program_id": "6f0c…",
  "program_name": "Galletas bandeja 12 pz",
  "similarity_percent": 86.4,
  "passed": true,
  "threshold_percent": 80.0,
  "calibrated": true,
  "roi": [80, 60, 240, 180],
  "present": true,
  "current_peak_percent": 91.2,
  "presence_percent": 15.0,
  "products_counted": 4,
  "last_product": { "index": 4, "similarity_percent": 29.3, "passed": false, "finished_at": 1765232100.5 }
}
```

En los frames que no tocaba comparar, el mensaje no trae `similarity` y el cliente conserva el último valor.

Sin programa activo, o con un `program_id` inexistente, la conexión se rechaza **sin abrir la cámara**: `error` `NO_ACTIVE_PROGRAM` o `PROGRAM_NOT_FOUND`, `recoverable: false` y cierre 1008.

### La ROI y la foto modelo

La ROI se aplica **solo al video**: la foto modelo se compara completa. Así funciona el flujo de la pantalla principal: se sube o captura la foto del producto, se dibuja la ROI donde pasa el producto en la cámara, y se compara lo que hay dentro de esa zona contra la foto.

## Paso de cada producto

`ProductPassTracker` (en `app/services/product_pass.py`) usa la curva de similitud porque la línea no avisa cuándo hay un producto:

1. Si la similitud se mantiene en **≥ 15 %** durante 2 lecturas, hay un producto pasando.
2. Mientras pasa, se guarda el **máximo** (el momento en que quedó mejor alineado).
3. Cuando baja de **10 %** (15 − 5 de margen) durante 2 lecturas, el producto terminó de pasar: su resultado es ese máximo, **OK** si alcanza el umbral del programa y **NO CUMPLE** si no.

La presencia es baja a propósito: con 50 %, una bandeja con 3 galletas faltantes (~27 %) no se contaba y quedaba inadvertida.

## Agregar fotos buenas desde la cámara

`POST /inspection-programs/{id}/good-samples` (multipart, `image`) agrega una foto de producto bueno y recalibra. La interfaz la usa para capturar la zona de la ROI con la misma cámara e iluminación de la línea, que es la mejor calibración posible.

## Prueba con el modelo real

Línea simulada a ~30 FPS con bandejas sintéticas y banda vacía entre una y otra, programa calibrado con 10 fotos buenas:

| Producto | Resultado |
|---|---|
| Bandeja buena | 100 % · OK |
| 3 galletas faltantes | 29,3 % · NO CUMPLE |
| Bandeja buena, corrida 12 px | 100 % · OK |

Los 99 frames del periodo trajeron similitud (`detections_status: ok`), sin vencer el plazo.

## Pruebas

```bash
cd backend
python -m pytest tests/test_similarity_stream.py -v
```

18 pruebas: el detector de paso (máximo como resultado, no cumple, lecturas sueltas, valores que oscilan, varios productos, productos muy defectuosos), los datos extra del stream y el WebSocket completo (rechazos, similitud por frame, producto bueno y defectuoso, ROI, ROI en vivo, programa concreto y liberación de la cámara). `tests/test_inspection_programs.py` cubre el endpoint de fotos buenas.

## Limitaciones

- **Una bandeja completamente vacía no se cuenta:** su similitud es igual a la de la banda vacía (~0 %). Detectarla requeriría comparar también contra una foto de la banda vacía.
- **Hereda el límite del método:** defectos pequeños (una galleta rota o quemada) pasan.
- **Un solo cliente:** como todo el stream, una sola conexión a la cámara a la vez.
- **El programa se lee al conectar:** si se edita durante la inspección, el cambio aplica al reconectar.
