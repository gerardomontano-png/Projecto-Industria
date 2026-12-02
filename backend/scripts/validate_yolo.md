# Validador del modelo YOLO local y su contrato (OMC-102)

`scripts/validate_yolo.py` es una herramienta de diagnóstico **estricta** que se
corre a mano, en un entorno **completo** (con el modelo y sus dependencias
instalados, p. ej. la Raspberry Pi o un despliegue real), antes de una demo o una
ronda de pruebas. No modifica nada ni forma parte del arranque del servidor.

## Cómo se ejecuta

Desde la carpeta `backend`, en un entorno con el modelo instalado:

```
python scripts/validate_yolo.py
```

## Qué comprueba

1. **Contrato (lógica pura).** Valida, contra los esquemas reales del backend,
   que el bounding box sea un **objeto `{x1, y1, x2, y2}`** y no una lista.
2. **App y endpoints en vivo (estricto).** Levanta la app con un cliente de
   prueba y exige:
   - `GET /models` responde **200**;
   - `POST /inference/localization` responde **200**, su respuesta cumple el
     contrato (bbox objeto) e **incluye `latency_ms`**.

## Comportamiento ante fallas

Este validador **falla** (código de salida `1`) si falta la app, una
dependencia o el modelo, o si un endpoint no responde correctamente. **No marca
esos casos como "omitidos":** detectar un entorno incompleto es justamente su
propósito.

- Código de salida `0`: todas las comprobaciones pasaron.
- Código de salida `1`: alguna comprobación falló (se imprime el detalle).

> **Importante:** en una máquina de desarrollo **sin** el modelo ni `ultralytics`,
> el validador fallará a propósito: `POST /inference/localization` responderá 503
> y el script lo reportará como falla, indicando que el entorno no está listo para
> inferencia real. Eso es lo esperado. Las **pruebas automatizadas** de la suite
> (`tests/test_inference_validation.py` y `tests/test_validate_yolo.py`) sí corren
> sin el modelo, porque usan dobles.
