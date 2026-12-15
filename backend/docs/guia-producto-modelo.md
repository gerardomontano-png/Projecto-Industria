# Guía: inspección por producto modelo desde la pantalla principal — PR 4

Cómo usar la inspección por producto modelo de punta a punta: subir la foto del producto impecable, marcar la zona con la ROI e inspeccionar en vivo viendo el % de coincidencia sobre esa zona.

Detalles técnicos: `similitud-producto-modelo.md` (PR 1), `programas-inspeccion.md` (PR 2) e `inspeccion-en-vivo.md` (PR 3).

## Preparación (una sola vez)

```bash
cd backend
python -m pip install -r requirements.txt
mkdir -p data
python -m alembic upgrade head      # crea las tablas de programas de inspección
```

## Uso

1. Levanta el backend (`python -m uvicorn app.main:app --port 8000 --workers 1`) y el frontend (`npm run dev` en `frontend`), y abre `http://localhost:5173`.
2. **Marca la zona:** en el menú izquierdo, **Imagen → ROI**, dibuja un rectángulo sobre el video donde pasa (o se coloca) el producto.
3. **Carga el producto modelo:** en **Inspección → Producto modelo**:
   - Escribe un nombre.
   - Pulsa **Subir foto** (una foto del producto impecable) o **Tomar de la cámara (zona ROI)** con el producto bueno colocado en la zona. Tomarla de la cámara da mejores resultados: misma cámara, misma luz.
   - Ajusta el umbral (80 % por defecto) y pulsa **Guardar y activar**.
4. **Calibra (recomendado):** coloca en la zona un producto bueno y pulsa **Agregar producto bueno (captura)**. Repite con 5 a 10 productos buenos distintos, moviéndolos un poco. Sin calibrar, el % es aproximado y solo detecta diferencias grandes.
5. **Inspecciona:** pulsa **Iniciar inspección**. Sobre la ROI aparece:
   - el **% de coincidencia en vivo**, en verde si alcanza el umbral y en rojo si no;
   - **"Último producto #N: X % · OK / NO CUMPLE"** cada vez que un producto termina de pasar por la zona;
   - "Sin calibrar" si el producto modelo no tiene fotos de producto bueno.
6. Para volver a la detección con YOLO, pulsa **Desactivar** en el panel del producto modelo.

## Comportamiento

- Con un producto modelo **activo**, "Iniciar inspección" usa la comparación contra él y no requiere un modelo de detección. Sin producto modelo activo, la inspección funciona igual que antes (YOLO).
- Se compara **solo la zona de la ROI** contra la foto modelo completa. Sin ROI se compara la imagen completa.
- La ROI se fija al iniciar la inspección; si la mueves, el cambio aplica al siguiente inicio (igual que en la detección).
- Puedes guardar varios productos modelo y cambiar entre ellos con **Usar este**. Solo uno está activo a la vez.

## Lo que detecta y lo que no

Detecta diferencias globales: producto equivocado, bandeja vacía o muy incompleta, una toma claramente distinta. **No detecta defectos pequeños** como una pieza rota o quemada; para eso hace falta detección de anomalías por zonas (PatchCore). Ver las limitaciones en los documentos de los PRs 1 y 3.
