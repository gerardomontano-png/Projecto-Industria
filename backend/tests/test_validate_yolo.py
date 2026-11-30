"""
Pruebas de las comprobaciones de contrato del validador YOLO (OMC-102).

Se ejercita la lógica pura del script scripts/validate_yolo.py: la revisión de
que el bounding box sea un OBJETO {x1, y1, x2, y2} y no una lista, que es el
punto exacto que motivó la tarea. No se levanta la app ni se carga el modelo;
estas pruebas corren solas y dejan el contrato documentado y verificado.
"""

import importlib.util
import pathlib
import sys

# El validador vive en scripts/, que no es un paquete, así que lo cargamos por ruta.
_RUTA_VALIDADOR = pathlib.Path(__file__).resolve().parent.parent / "scripts" / "validate_yolo.py"
_spec = importlib.util.spec_from_file_location("validate_yolo", _RUTA_VALIDADOR)
assert _spec is not None and _spec.loader is not None
validate_yolo = importlib.util.module_from_spec(_spec)
# El módulo debe estar en sys.modules ANTES de ejecutarlo: sus @dataclass buscan
# su propio módulo por nombre al crearse, y sin esto fallarían.
sys.modules[_spec.name] = validate_yolo
_spec.loader.exec_module(validate_yolo)


def test_un_bbox_objeto_valido_no_tiene_problemas():
    assert validate_yolo.revisar_bbox_es_objeto({"x1": 1.0, "y1": 2.0, "x2": 3.0, "y2": 4.0}) is None


def test_un_bbox_lista_es_rechazado_con_mensaje_claro():
    mensaje = validate_yolo.revisar_bbox_es_objeto([1.0, 2.0, 3.0, 4.0])
    assert mensaje is not None
    assert "lista" in mensaje or "objeto" in mensaje


def test_un_bbox_al_que_le_faltan_claves_es_rechazado():
    mensaje = validate_yolo.revisar_bbox_es_objeto({"x1": 1.0, "y1": 2.0})
    assert mensaje is not None
    assert "x2" in mensaje and "y2" in mensaje


def test_un_bbox_con_coordenadas_no_numericas_es_rechazado():
    mensaje = validate_yolo.revisar_bbox_es_objeto({"x1": "a", "y1": 2.0, "x2": 3.0, "y2": 4.0})
    assert mensaje is not None
    assert "numéricas" in mensaje


def test_un_booleano_no_cuenta_como_coordenada():
    mensaje = validate_yolo.revisar_bbox_es_objeto({"x1": True, "y1": 2.0, "x2": 3.0, "y2": 4.0})
    assert mensaje is not None


def test_el_payload_de_localizacion_valido_pasa():
    payload = {
        "model_id": "demo",
        "image_width": 640,
        "image_height": 480,
        "detections": [
            {"class_id": 0, "class_name": "pieza", "confidence": 0.9,
             "bbox": {"x1": 10.0, "y1": 20.0, "x2": 110.0, "y2": 160.0}}
        ],
    }
    assert validate_yolo.validar_payload_localizacion(payload) == []


def test_el_payload_de_localizacion_con_bbox_lista_falla():
    payload = {
        "model_id": "demo",
        "image_width": 640,
        "image_height": 480,
        "detections": [
            {"class_id": 0, "class_name": "pieza", "confidence": 0.9,
             "bbox": [10.0, 20.0, 110.0, 160.0]}
        ],
    }
    assert validate_yolo.validar_payload_localizacion(payload) != []


def test_el_esquema_detection_rechaza_un_bbox_lista():
    assert validate_yolo._bbox_lista_es_rechazado() is True


def test_la_capa_de_contrato_pasa_completa():
    resultado = validate_yolo.validar_contrato()
    assert resultado.estado == validate_yolo.PASS
