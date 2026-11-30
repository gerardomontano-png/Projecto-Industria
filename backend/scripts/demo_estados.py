"""
Demostración reproducible del contrato de estados del WebSocket de inferencia.

Simula cuatro escenarios y muestra la secuencia de estados que recibe el
cliente en cada uno. No necesita cámara ni modelo.

Ejecutar desde la carpeta backend:
    python scripts/demo_estados.py
"""
from __future__ import annotations
import asyncio, contextlib, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import numpy as np
from app.services.camera_session_manager import CameraSession, SessionError

def titulo(t): print(f"\n{'─'*70}\n{t}\n{'─'*70}")

class FakeWS:
    def __init__(self): self.msgs=[]; self.close_code=None; self._d=asyncio.Event(); self.sent=0
    async def accept(self): ...
    async def send_json(self,d): self.msgs.append(d)
    async def send_bytes(self,d): self.sent+=1
    async def receive(self): await self._d.wait(); return {"type":"websocket.disconnect","code":1000}
    async def close(self,code=1000): self.close_code=code
    def disconnect(self): self._d.set()

class FakeManager:
    state=type("S",(),{"value":"streaming"})()
    def __init__(self,err=None): self._e=err; self.session=None; self.released=[]
    async def acquire(self,c,cid):
        if self._e: raise self._e
        self.session=CameraSession(); return self.session
    async def release(self,cid): self.released.append(cid)

async def _serve(ws,mgr,infer=None):
    from app.services.stream_runner import serve_camera_stream
    await serve_camera_stream(ws,mgr,"0","listo",infer=infer)

def secuencia(ws):
    out=[]
    for m in ws.msgs:
        if m.get("type")=="state": out.append(m["state"])
        elif m.get("type")=="error": out.append(f"error({m['code']}, recuperable={m['recoverable']})")
    return " → ".join(out)

async def escenario_normal():
    ws=FakeWS(); mgr=FakeManager()
    t=asyncio.create_task(_serve(ws,mgr))
    await asyncio.sleep(0.02); mgr.session.frames.publish(np.zeros((8,8,3),dtype=np.uint8),0.0)
    await asyncio.sleep(0.02); ws.disconnect()
    with contextlib.suppress(Exception): await asyncio.wait_for(t,timeout=2)
    return ws,mgr

async def escenario_detenida():
    ws=FakeWS(); mgr=FakeManager()
    t=asyncio.create_task(_serve(ws,mgr))
    await asyncio.sleep(0.02)
    mgr.session.frames.close("La sesión fue detenida por un operador.", code="SESSION_STOPPED")
    with contextlib.suppress(Exception): await asyncio.wait_for(t,timeout=2)
    return ws,mgr

async def escenario_ocupada():
    ws=FakeWS(); mgr=FakeManager(err=SessionError("CAMERA_BUSY"))
    await _serve(ws,mgr); return ws,mgr

async def escenario_fallo():
    def infer_malo(f): raise RuntimeError("el modelo reventó")
    ws=FakeWS(); mgr=FakeManager()
    t=asyncio.create_task(_serve(ws,mgr,infer=infer_malo))
    await asyncio.sleep(0.02); mgr.session.frames.publish(np.zeros((8,8,3),dtype=np.uint8),0.0)
    with contextlib.suppress(Exception): await asyncio.wait_for(t,timeout=2)
    return ws,mgr

def main():
    titulo("1. Sesión normal: el cliente se conecta, transmite y se desconecta")
    ws,mgr=asyncio.run(escenario_normal())
    print(f"  {secuencia(ws)}")
    print(f"  sesión liberada: {len(mgr.released)==1} | código de cierre: {ws.close_code}")

    titulo("2. Un operador detiene la sesión")
    ws,mgr=asyncio.run(escenario_detenida())
    print(f"  {secuencia(ws)}")
    stopped=[m for m in ws.msgs if m.get('state')=='stopped'][0]
    print(f"  causa: {stopped['cause']} | sesión liberada: {len(mgr.released)==1} | cierre: {ws.close_code}")

    titulo("3. La cámara ya está ocupada por otro cliente")
    ws,mgr=asyncio.run(escenario_ocupada())
    print(f"  {secuencia(ws)}")
    print(f"  (error recuperable: el cliente puede reintentar luego) | cierre: {ws.close_code}")

    titulo("4. Falla la inferencia")
    ws,mgr=asyncio.run(escenario_fallo())
    print(f"  {secuencia(ws)}")
    print(f"  (error NO recuperable) | cierre: {ws.close_code}")

    titulo("Resumen")
    print("  Los cinco estados del contrato: connecting, active, stopped, disconnected, error.")
    print("  Cada error trae código estable, descripción y si es recuperable.")
    print("  Un cierre ordenado libera la sesión y deja el servicio listo (compatible con M07).")

if __name__ == "__main__":
    main()
