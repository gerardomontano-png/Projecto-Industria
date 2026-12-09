# Programas de inspección por producto modelo — PR 2

## Objetivo

Guardar, por línea o producto, todo lo necesario para inspeccionar contra un producto modelo: la foto del producto impecable, las fotos de producto bueno para calibrar, la ROI, el umbral y la cámara. Es la base del "IDE" de inspección: un programa por línea, sin tocar código.

Se construye sobre el motor de similitud del PR 1 (`docs/similitud-producto-modelo.md`). La inspección en vivo y la interfaz van en los PRs siguientes.

## Conceptos

- **Programa:** nombre único, cámara (`camera_id`, por ejemplo `"0"`), umbral (80 % por defecto), ROI opcional y método (`similarity`).
- **Fotos:** una foto del producto modelo (`reference`) y hasta 20 de producto bueno (`good`). Se guardan en la base tal como se subieron.
- **Procesado:** al crear el programa o cambiar sus fotos o su ROI, se calcula una vez el prototipo y la calibración, y se guardan. Cada inspección los reutiliza (unos 25 ms por imagen). Si cambia el modelo de similitud, se reprocesan solos desde las fotos guardadas.
- **Programa activo:** solo uno a la vez, garantizado por un índice único parcial en la base. Es el que usará la inspección en vivo.

## Endpoints

| Método y ruta | Qué hace | Respuesta |
|---|---|---|
| `POST /inspection-programs` | Crear (multipart: `name`, `reference_image`, `good_samples`, `camera_id`, `threshold_percent`, `x1`…`y2`) | 201 con el programa |
| `GET /inspection-programs` | Listar, ordenados por nombre | 200 |
| `GET /inspection-programs/active` | Programa activo | 200, o 404 `NO_ACTIVE_PROGRAM` |
| `POST /inspection-programs/active/inspect` | Inspeccionar una imagen con el programa activo | 200 con el resultado |
| `GET /inspection-programs/{id}` | Ver un programa | 200, o 404 `PROGRAM_NOT_FOUND` |
| `PATCH /inspection-programs/{id}` | Editar `name`, `camera_id`, `threshold_percent` o `roi` (JSON; `"roi": null` la quita) | 200 |
| `PUT /inspection-programs/{id}/images` | Reemplazar las fotos y recalibrar | 200 |
| `GET /inspection-programs/{id}/images/{image_id}` | Descargar una foto (para mostrarla en la interfaz) | 200 con la imagen |
| `POST /inspection-programs/{id}/activate` | Activar; desactiva el anterior | 200 |
| `POST /inspection-programs/{id}/deactivate` | Desactivar | 200 |
| `POST /inspection-programs/{id}/inspect` | Inspeccionar una imagen con ese programa | 200 con el resultado |
| `DELETE /inspection-programs/{id}` | Borrar el programa y sus fotos | 204 |

El resultado de una inspección es el mismo del PR 1, más `program_id` y `roi`:

```json
{
  "model_id": "efficientnet_b0-imagenet",
  "similarity_percent": 86.4,
  "passed": true,
  "threshold_percent": 80.0,
  "raw_similarity": 0.9761,
  "calibration": { "calibrated": true, "samples": 10, "good_mean": 0.9818, "floor": 0.9318 },
  "program_id": "6f0c…",
  "roi": null
}
```

Errores: nombre repetido → **409** `PROGRAM_NAME_TAKEN`; programa inexistente → **404**; foto ilegible, nombre vacío, ROI incompleta o fuera de la imagen, o más de 20 fotos buenas → **400**; umbral fuera de 0–100 → **422**; cuerpo mayor a `MAX_UPLOAD_BYTES` → **413**. Las rutas `/inspection-programs` quedan bajo el mismo límite de subida que `/inference`.

## Base de datos

Dos tablas nuevas (`inspection_programs` e `inspection_program_images`) en la migración `0002_inspection_programs`, documentadas en `docs/J01-modelo-de-datos.md`. Reglas que la base garantiza:

- Un solo programa activo (índice único parcial, válido en SQLite y PostgreSQL).
- La ROI va completa (las cuatro coordenadas) o no va, y siempre con área.
- Umbral entre 0 y 100; nombre único y no vacío.
- Al borrar un programa se borran sus fotos (`ON DELETE CASCADE`).

Para crear las tablas en un equipo nuevo, desde `backend`:

```bash
python -m pip install -r requirements.txt   # incluye alembic
mkdir -p data                                # SQLite no crea la carpeta
python -m alembic upgrade head
```

## Pruebas

```bash
cd backend
python -m pytest tests/test_inspection_programs.py -v
```

29 pruebas, con una base SQLite temporal por prueba y un extractor determinista (sin red ni pesos). Cubren crear, listar, ver, descargar fotos, validaciones (nombre repetido o vacío, foto inválida, ROI incompleta o fuera de la imagen, demasiadas fotos, umbral y tamaño de subida), programa activo, inspeccionar (con calibración, ROI y umbral del programa, sin reprocesar las fotos y reprocesándolas si cambia el modelo), editar, reemplazar fotos, borrar con sus fotos y las reglas de la base (dos activos, ROI incompleta).

`test_persistence.py` verifica además que la migración crea exactamente el esquema del modelo y que se puede revertir.

## Prueba de punta a punta (modelo real)

Con la base migrada y las bandejas sintéticas de `scripts/demo_similitud.py`, creando un programa calibrado con 10 fotos buenas, activándolo e inspeccionando por `POST /inspection-programs/active/inspect`, se obtienen los mismos resultados que en el PR 1: bandejas buenas al 100 %, 3 o más galletas faltantes y bandeja vacía NO CUMPLE, y una galleta faltante, rota o quemada pasa (limitación del método global).

## Limitaciones y pendientes

- **Sin autenticación:** cualquiera con acceso a la API puede crear o borrar programas, igual que el resto de los endpoints actuales.
- **Fotos en la base:** con 21 fotos de 1–2 MB por programa es razonable; si crecen mucho, convendría moverlas a almacenamiento de archivos.
- **`camera_id` sin llave foránea:** las cámaras de la aplicación todavía no se registran en la tabla `cameras`.
- **Siguiente PR:** inspección en vivo con el programa activo, detectando el paso de cada producto.
