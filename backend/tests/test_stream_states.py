"""
Pruebas del mapeo de estados de ciclo de vida del stream (OMC-21).

Se ejercita la función pura `state_for_cause`, que es el corazón de la tarea: a
partir de la causa de un cierre decide qué etiqueta de ciclo de vida verá el
cliente. Al ser una función sin dependencias (ni sockets ni cámaras), estas
pruebas corren solas y documentan el contrato de forma legible.
"""

from app.services.stream_states import (
    STATE_ACTIVE,
    STATE_CONNECTING,
    STATE_DISCONNECTED,
    STATE_ERROR,
    STATE_STOPPED,
    state_for_cause,
)


def test_un_operador_que_detiene_la_sesion_es_stopped():
    # Fin a propósito de la sesión: para el cliente es un cierre limpio.
    assert state_for_cause("SESSION_STOPPED") == STATE_STOPPED


def test_el_cierre_normal_del_slot_es_stopped():
    assert state_for_cause("STREAM_CLOSED") == STATE_STOPPED


def test_el_apagado_del_servicio_es_stopped():
    assert state_for_cause("SERVICE_SHUTTING_DOWN") == STATE_STOPPED
    assert state_for_cause("SERVICE_SHUTDOWN") == STATE_STOPPED


def test_la_expulsion_del_cliente_es_disconnected():
    # A este cliente lo sacó un operador: no es un fallo, pero tampoco un stop
    # de la sesión; se distingue para que el frontend pueda explicarlo bien.
    assert state_for_cause("CLIENT_DISCONNECTED") == STATE_DISCONNECTED


def test_los_fallos_de_camara_y_de_stream_son_error():
    assert state_for_cause("CAMERA_READ_ERROR") == STATE_ERROR
    assert state_for_cause("CAMERA_STALLED") == STATE_ERROR
    assert state_for_cause("CAMERA_UNAVAILABLE") == STATE_ERROR
    assert state_for_cause("CAMERA_NO_FRAMES") == STATE_ERROR
    assert state_for_cause("STREAM_ERROR") == STATE_ERROR


def test_los_rechazos_por_politica_se_muestran_como_error():
    # Cámara ocupada o cámara distinta: del lado del servidor es una decisión
    # deliberada, pero para el cliente "no pude entrar" se muestra como error.
    assert state_for_cause("CAMERA_BUSY") == STATE_ERROR
    assert state_for_cause("CAMERA_MISMATCH") == STATE_ERROR


def test_una_causa_desconocida_cae_en_error():
    # Ante una causa nueva que todavía no mapeamos, el valor seguro es error:
    # nunca inventamos un "stopped" que oculte un problema real.
    assert state_for_cause("ALGO_QUE_NO_EXISTE_AUN") == STATE_ERROR


def test_sin_causa_tambien_es_error():
    assert state_for_cause(None) == STATE_ERROR


def test_las_etiquetas_son_cadenas_estables_del_contrato():
    # El frontend consume estos valores tal cual, así que su texto es contrato.
    assert STATE_CONNECTING == "connecting"
    assert STATE_ACTIVE == "active"
    assert STATE_STOPPED == "stopped"
    assert STATE_DISCONNECTED == "disconnected"
    assert STATE_ERROR == "error"
