# Validador del modelo YOLO local y su contrato (OMC-102)

`scripts/validate_yolo.py` es una herramienta de diagnóstico que se corre a mano,
antes de una demo o una ronda de pruebas, para confirmar que el backend de
inferencia está sano. No modifica nada ni forma parte del arranque del servidor:
solo observa y reporta.

## Cómo se ejecuta

Desde la carpeta `backend`:

```
python scripts/validate_yolo.py
```

## Qué comprueba

El validador corre tres capas independientes. Si alguna no se puede ejecutar en el
entorno actual, se marca como **OMITIDA** y las demás continúan.

1. **Contrato (siempre corre).** Valida, contra los esquemas reales del backend,
   que una respuesta de detección cumpla el contrato y, en particular, que el
   bounding box sea un **objeto `{x1, y1, x2, y2}`** y no una lista. `map_bbox()`
   ya entrega ese objeto, así que el validador espera un objeto; un bbox en forma
   de lista se reporta como inválido.
2. **Modelo local.** Pregunta al servicio de inferencia qué modelos conoce y en
   qué estado está el motor (listo, apagado o en error), con la misma información
   que expone `GET /models`.
3. **Endpoints en vivo.** Con un cliente de prueba en proceso, consulta
   `GET /models` y envía una imagen sintética a `/inference/localization` para
   confirmar que la respuesta real cumple el contrato.

## Código de salida

- `0` — ninguna comprobación que se ejecutó falló.
- `1` — alguna comprobación de **contrato** falló.

Las capas **OMITIDAS** no hacen fallar al script: indican que el entorno no daba
para ejecutarlas (por ejemplo, el modelo no está instalado), no que algo esté mal.

> Nota: la capa 3 busca la instancia FastAPI en `app.main`, `app.api.main`,
> `app.app` y `main`. Si en este proyecto la app vive en otro módulo, basta con
> añadir esa ruta en la función `_descubrir_app()`.
