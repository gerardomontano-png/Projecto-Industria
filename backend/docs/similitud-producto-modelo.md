# Similitud contra un producto modelo (golden sample) — PR 1

## Objetivo

Dar el primer paso hacia la inspección por producto modelo: subir la foto de un producto impecable y saber, en porcentaje, qué tan parecida es otra imagen a él, con un criterio de aprobación (80 % por defecto).

Este PR solo incluye el **motor y un endpoint para probarlo con imágenes**. La inspección en vivo, los programas de inspección guardados y la interfaz van en los PRs siguientes.

## Cómo funciona

1. **Vector de características.** Un modelo preentrenado (EfficientNet-B0 de torchvision, entrenado con ImageNet) convierte cada imagen en un vector de 1280 valores que resume su contenido. Corre en CPU, tarda unos 3 s en cargarse la primera vez y unos 25 ms por imagen después.
2. **Similitud cruda.** Es el coseno entre el vector de la imagen y el del producto modelo: 1.0 significa idénticas para el modelo.
3. **Porcentaje.** El coseno crudo no es un porcentaje calibrado (dos objetos distintos pueden dar 0.6–0.8), así que se traduce con una escala:

   ```
   % = (coseno − piso) / (típico_bueno − piso) × 100, recortado a [0, 100]
   ```

   | Modo | típico_bueno | piso | Cuándo usarlo |
   |---|---|---|---|
   | **Sin calibrar** (solo la foto modelo) | 1.0 | 0.5 | Pruebas rápidas. Solo detecta diferencias grandes |
   | **Calibrado** (con fotos de producto bueno) | Similitud promedio de los buenos | 10 desviaciones por debajo | Uso real. El 80 % equivale a "2 desviaciones por debajo de un producto bueno típico" |

   En la calibración, cada foto buena se compara contra el promedio de las **demás**, para no medir su parecido consigo misma.

## Endpoint

`POST /inference/similarity` (multipart/form-data)

| Campo | Tipo | Descripción |
|---|---|---|
| `image` | archivo, obligatorio | Imagen a inspeccionar |
| `reference_image` | archivo, obligatorio | Producto modelo |
| `good_samples` | archivos, opcional, máx. 20 | Fotos de producto bueno para calibrar |
| `threshold` | query, 0–100, por defecto 80 | Umbral de aprobación en % |
| `x1`, `y1`, `x2`, `y2`, `clamp` | query, opcional | ROI; se recorta igual en **todas** las imágenes, que deben venir de la misma cámara |

Respuesta:

```json
{
  "model_id": "efficientnet_b0-imagenet",
  "similarity_percent": 86.4,
  "passed": true,
  "threshold_percent": 80.0,
  "raw_similarity": 0.9761,
  "calibration": { "calibrated": true, "samples": 10, "good_mean": 0.9818, "floor": 0.9318 },
  "roi": null
}
```

Errores: imagen ilegible, ROI inválida o más de 20 fotos de calibración → **400**; falta un archivo obligatorio → **422**; cuerpo mayor a `MAX_UPLOAD_BYTES` (25 MiB en total) → **413**; el modelo no se pudo cargar → **503** con mensaje genérico (el detalle va al log).

La ruta vive bajo `/inference` para quedar cubierta por el límite de tamaño de subida (BUG-18).

## Resultados de referencia

Con bandejas de galletas sintéticas (`python scripts/demo_similitud.py --sinteticas`), calibrado con 10 fotos buenas que varían en posición (±15 px) y brillo:

| Caso | Similitud | Resultado con 80 % |
|---|---|---|
| Buena (otra pieza, corrida 12 px o más oscura) | 100 % | OK |
| 1 galleta faltante | 80 % | OK, en el límite |
| 3 galletas faltantes | 29 % | NO CUMPLE |
| 6 galletas faltantes / bandeja vacía | 0 % | NO CUMPLE |
| 2 galletas rotas | 97 % | OK |
| 2 galletas quemadas | 99,7 % | OK |

Sin calibrar, solo fallan la bandeja vacía y la de 6 faltantes.

## Limitaciones conocidas

- **Detecta diferencias globales, no defectos pequeños.** El método compara la imagen completa como un solo vector: identifica producto equivocado, bandeja vacía o muy incompleta, o una toma claramente distinta. Una galleta rota, quemada o una sola faltante casi no cambian el vector y pasan. Para eso hace falta detección de anomalías por zonas entrenada con producto bueno (PatchCore, ya previsto en el registro de modelos) o mayor resolución sobre cada pieza.
- **Se probó comparar por zonas** (mapa de características de 7×7): mejora la tolerancia a la posición, pero tampoco detecta bien una sola galleta rota, porque a esa resolución una galleta ocupa menos de una zona. Por eso no se incluyó.
- **La calibración define el umbral.** Las fotos buenas deben mostrar la variación normal de la línea (posición, iluminación y lotes). Si no incluyen esa variación, productos buenos pueden quedar por debajo del 80 %.
- **Datos sintéticos.** Los resultados de arriba son con imágenes generadas. Hay que repetirlos con fotos reales de la línea.
- **El porcentaje no es una probabilidad.** Es una escala relativa al producto modelo y a sus fotos buenas.

## Pruebas

Corren sin red ni pesos: el extractor se reemplaza por uno determinista. La prueba con el modelo real se ejecuta solo si los pesos de EfficientNet-B0 ya están en la caché de torch.

```powershell
cd backend
python -m pytest tests/test_similarity.py -v
```

Cubren la escala de porcentaje, la calibración (incluido que no compara cada foto consigo misma), el servicio y el endpoint: imagen igual, producto incompleto, umbral, ROI, ROI inválida, imagen inválida, límite de fotos, error del modelo sin datos internos y límite de tamaño de subida.

## Demostración

```powershell
cd backend
python scripts/demo_similitud.py --sinteticas
python scripts/demo_similitud.py --modelo modelo.jpg --buenas buenas/ prueba1.jpg prueba2.jpg
```

## Siguientes PRs

1. Programas de inspección guardados (producto modelo, fotos de calibración, ROI y umbral por línea).
2. Inspección en vivo con detección del paso de cada producto y resultado "último producto: OK / NO CUMPLE".
3. Interfaz en la pantalla principal.
4. Validación con imágenes reales.
