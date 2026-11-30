"""Genera Foto_a_3D_Colab.ipynb. Uso: python _generar_cuaderno.py Foto_a_3D_Colab.ipynb"""
import json, sys

OUT = sys.argv[1]
HY_COMMIT = "f8db63096c8282cb27354314d896feba5ba6ff8a"
cells = []

def md(s): cells.append({"cell_type": "markdown", "metadata": {}, "source": s.strip("\n")})
def code(s): cells.append({"cell_type": "code", "metadata": {"cellView": "form"},
                           "execution_count": None, "outputs": [], "source": s.strip("\n")})

md("""
# 🐶➡️🧊 Foto a 3D para imprimir (1 a 4 fotos)

Convierte **una o varias fotos** de un objeto en un **`.stl` listo para tu impresora 3D**,
gratis, usando la GPU de Google Colab.

**Cómo se usa:** ejecuta las celdas **en orden** con el botón ▶️ que aparece a la izquierda de cada una.

| Paso | Qué hace |
|---|---|
| **0** | Activar la GPU (solo la 1ª vez) |
| **1** | Instala todo (~3-5 min, una vez por sesión) |
| **2** | Eliges cuántas fotos y el tamaño |
| **3** | Subes las fotos |
| **4** | Crea el 3D y descarga el `.stl` |

### 0️⃣ Activar la GPU (obligatorio)
Menú **Entorno de ejecución → Cambiar tipo de entorno de ejecución → `T4 GPU` → Guardar**.

### 📸 Consejos para las fotos
- **Frente** (obligatoria): el objeto mirando a la cámara, entero, bien iluminado.
- **Costado izquierdo**: la figura mira hacia la **izquierda** de la foto.
- **Costado derecho**: la figura mira hacia la **derecha** de la foto.
- **Espalda**: el objeto visto desde atrás.
- Toma todas a **la misma distancia y altura**, idealmente con fondo liso.
- Con **una sola foto** también funciona, y entonces vale una foto en ángulo de ¾. Con **varias**, la de *frente* debe ser realmente de frente.

<sub>Modelo de IA: Hunyuan3D-2 / 2mv de Tencent (licencia comunitaria: uso permitido fuera de la UE, el Reino Unido y Corea del Sur).
Para quitar el fondo: rembg (BRIA RMBG, uso no comercial).</sub>
""")

code(f'''
#@title 1️⃣ Preparar Colab (instala todo, ~3-5 min) {{ display-mode: "form" }}
import os, sys, subprocess, torch

if not torch.cuda.is_available():
    raise SystemExit("⚠️ No hay GPU. Ve a: Entorno de ejecución → Cambiar tipo de entorno "
                     "de ejecución → T4 GPU → Guardar. Luego vuelve a ejecutar esta celda.")
print("✅ GPU:", torch.cuda.get_device_name(0))

def sh(cmd):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout[-3000:], r.stderr[-3000:])
        raise SystemExit(f"❌ Falló: {{cmd}}")

HY_DIR = "/content/Hunyuan3D-2"
if not os.path.exists(HY_DIR):
    print("⏳ Descargando Hunyuan3D-2 ...")
    sh(f"git clone -q https://github.com/Tencent-Hunyuan/Hunyuan3D-2.git {{HY_DIR}}")
    sh(f"git -C {{HY_DIR}} checkout -q {HY_COMMIT}")

print("⏳ Instalando librerías ...")
sh("pip uninstall -y -q onnxruntime")  # evita conflicto con la versión GPU
sh("pip install -q pymeshlab pygltflib 'rembg[gpu]' manifold3d trimesh fast_simplification "
   "accelerate einops omegaconf opencv-python-headless scikit-image")
# Hunyuan3D necesita transformers 4.x (la 5 renombró las capas de DINOv2) y eso
# obliga a huggingface_hub < 1.0, compatible con diffusers 0.35. Se fijan juntas.
import importlib.metadata as _md
_PKGS = [("transformers", "transformers"), ("diffusers", "diffusers"),
         ("huggingface_hub", "huggingface_hub")]
def _versiones():
    out = {{}}
    for _pkg, _ in _PKGS:
        try:
            out[_pkg] = _md.version(_pkg)
        except _md.PackageNotFoundError:
            out[_pkg] = None
    return out
_antes = _versiones()
sh("pip install -q 'transformers>=4.48,<5' 'diffusers==0.35.2' 'huggingface_hub<1.0'")
_despues = _versiones()

_reiniciar = []
for _pkg, _mod in _PKGS:
    print(f"   {{_pkg}} {{_despues[_pkg]}}")
    _cargado = any(m == _mod or m.startswith(_mod + ".") for m in sys.modules)
    if _cargado and _antes[_pkg] != _despues[_pkg]:
        _reiniciar.append(_pkg)
if _reiniciar:
    raise SystemExit("🔄 Hay que reiniciar para usar las versiones correctas (" + ", ".join(_reiniciar) + "):\\n"
                     "   Menú Entorno de ejecución → Reiniciar sesión, y luego vuelve a "
                     "ejecutar desde la celda 1 (será rápido, ya está instalado).")
if HY_DIR not in sys.path:
    sys.path.insert(0, HY_DIR)

from hy3dgen.shapegen import Hunyuan3DDiTFlowMatchingPipeline  # prueba de importación
print("✅ Listo. Sigue con el paso 2.")
''')

code('''
#@title 🔧 Funciones para dejar la malla imprimible (ejecútala, no hay que tocar nada) { display-mode: "form" }
import numpy as np, trimesh

def reducir(malla, max_triangulos):
    """Baja la cantidad de triángulos (archivo más liviano) sin perder detalle visible."""
    if not max_triangulos or len(malla.faces) <= max_triangulos:
        return malla
    antes = len(malla.faces)
    try:
        malla = malla.simplify_quadric_decimation(face_count=int(max_triangulos))
        print(f"   Triángulos: {antes:,} → {len(malla.faces):,}")
    except Exception as e:
        print(f"   (no se pudo reducir: {e})")
    return malla

def limpiar(malla, suavizado, max_triangulos=0):
    malla.merge_vertices()
    malla.update_faces(malla.nondegenerate_faces())
    malla.update_faces(malla.unique_faces())
    malla.remove_unreferenced_vertices()
    piezas = malla.split(only_watertight=False)
    if len(piezas) > 1:
        mayor = max(len(p.faces) for p in piezas)
        piezas = [p for p in piezas if len(p.faces) >= 0.05 * mayor]
        print(f"   {len(piezas)} pieza(s) conservada(s), trozos sueltos eliminados")
        malla = trimesh.util.concatenate(piezas)
    trimesh.repair.fill_holes(malla)
    trimesh.repair.fix_normals(malla)
    if suavizado > 0:
        trimesh.smoothing.filter_taubin(malla, lamb=0.5, nu=-0.53, iterations=int(suavizado))
    return reducir(malla, max_triangulos)

def girar(malla, rot):
    if not rot or rot == "ninguna":
        return malla
    for parte in rot.split(","):
        parte = parte.strip().lower()
        eje = {"x": [1, 0, 0], "y": [0, 1, 0], "z": [0, 0, 1]}[parte[0]]
        malla.apply_transform(trimesh.transformations.rotation_matrix(
            np.radians(float(parte[1:])), eje))
    return malla

def a_manifold(malla):
    import manifold3d as m3d
    man = m3d.Manifold(m3d.Mesh(vert_properties=np.asarray(malla.vertices, np.float32),
                                tri_verts=np.asarray(malla.faces, np.uint32)))
    if man.status() != m3d.Error.NoError or man.is_empty():
        return None
    return man

def de_manifold(man):
    m = man.to_mesh()
    return trimesh.Trimesh(vertices=m.vert_properties[:, :3], faces=m.tri_verts, process=True)

def preparar_impresion(malla, altura_mm, corte_base_pct, pedestal_mm, margen_mm=5.0):
    import manifold3d as m3d
    malla.apply_scale(altura_mm / malla.extents[2])
    b = malla.bounds
    malla.apply_translation([-(b[0, 0] + b[1, 0]) / 2, -(b[0, 1] + b[1, 1]) / 2, -b[0, 2]])
    man = a_manifold(malla)
    if man is None:
        print("   Malla con defectos: reconstruyendo como sólido cerrado ...")
        vox = malla.voxelized(max(malla.extents) / 300).fill()
        malla = vox.marching_cubes
        malla.apply_transform(vox.transform)
        trimesh.smoothing.filter_taubin(malla, iterations=5)
        malla.apply_translation([0, 0, -malla.bounds[0, 2]])
        man = a_manifold(malla)
    if man is None:
        print("   ⚠️ No se pudo cerrar la malla; tu slicer suele repararla solo.")
        return malla
    if corte_base_pct > 0:
        z = altura_mm * corte_base_pct / 100.0
        man = man.trim_by_plane((0.0, 0.0, 1.0), z).translate((0.0, 0.0, -z))
        print(f"   Base aplanada (corte de {z:.1f} mm)")
    if pedestal_mm > 0:
        bb = man.bounding_box()
        mn, mx = bb[:3], bb[3:]
        r = max(mx[0] - mn[0], mx[1] - mn[1]) / 2 + margen_mm
        disco = m3d.Manifold.cylinder(pedestal_mm, r, r, 128).translate(
            ((mn[0] + mx[0]) / 2, (mn[1] + mx[1]) / 2, -pedestal_mm + 0.01))
        man = (man + disco).translate((0.0, 0.0, pedestal_mm - 0.01))
        print(f"   Pedestal: {pedestal_mm} mm de alto, Ø {2 * r:.0f} mm")
    return de_manifold(man)

def resumen(final, ruta):
    e = final.extents
    print(f"""
──────────────────────────────────────────
 ✅ LISTO: {ruta}
   Tamaño  : {e[0]:.1f} x {e[1]:.1f} x {e[2]:.1f} mm (ancho x fondo x alto)
   Triáng. : {len(final.faces):,}
   Cerrada : {'sí' if final.is_watertight else 'no (el slicer la reparará)'}
   Volumen : {final.volume / 1000:.1f} cm³ (≈ {final.volume / 1000 * 1.24:.0f} g de PLA al 100%)
──────────────────────────────────────────""")

print("✅ Funciones cargadas.")
''')

code('''
#@title 2️⃣ Opciones { display-mode: "form" }
#@markdown **¿Qué fotos vas a subir?** (la de frente siempre)
foto_costado = "ninguna"  #@param ["ninguna", "izquierda", "derecha", "ambas"]
foto_espalda = False  #@param {type:"boolean"}
#@markdown ---
#@markdown **Tamaño e impresión**
altura_mm = 100  #@param {type:"number"}
pedestal_mm = 0  #@param {type:"number"}
corte_base_pct = 2  #@param {type:"number"}
#@markdown Suavizado: 0-2 = rasgos marcados (cara, patas), 5-15 = superficie más lisa
suavizado = 2  #@param {type:"slider", min:0, max:30, step:1}
#@markdown Máximo de triángulos (300000 ≈ 15 MB; 0 = sin límite, archivo muy pesado)
max_triangulos = 300000  #@param {type:"number"}
#@markdown ---
#@markdown **Calidad**: *rápida* tarda unos segundos; *detallada* tarda más y se ve mejor
calidad = "detallada"  #@param ["rápida", "detallada"]
quitar_fondo = True  #@param {type:"boolean"}
#@markdown Modelo para quitar fondo: *automático* usa BRIA en la GPU (el mejor) y si falla usa isnet (liviano)
modelo_fondo = "automático"  #@param ["automático", "bria-rmbg", "isnet-general-use"]
#@markdown Si la figura sale acostada o de lado, cambia esto y repite solo el paso 4
rotar = "ninguna"  #@param ["ninguna", "x90", "x-90", "x180", "z90", "z-90", "z180"]

vistas = ["front"]
if foto_costado in ("izquierda", "ambas"): vistas.append("left")
if foto_costado in ("derecha", "ambas"):   vistas.append("right")
if foto_espalda: vistas.append("back")
NOMBRES = {"front": "FRENTE", "left": "COSTADO IZQUIERDO (mira a la izquierda)",
           "right": "COSTADO DERECHO (mira a la derecha)", "back": "ESPALDA"}
print("Vas a subir:", ", ".join(NOMBRES[v] for v in vistas))
print("Modo:", "1 foto" if len(vistas) == 1 else f"{len(vistas)} fotos (multivista)")
''')

code('''
#@title 3️⃣ Subir fotos { display-mode: "form" }
from google.colab import files
from PIL import Image
import io, matplotlib.pyplot as plt

fotos = {}
for v in vistas:
    print(f"\\n📤 Sube la foto de {NOMBRES[v]}:")
    subida = files.upload()
    if not subida:
        raise SystemExit("No se subió ninguna foto. Vuelve a ejecutar esta celda.")
    nombre, datos = next(iter(subida.items()))
    fotos[v] = Image.open(io.BytesIO(datos))
    NOMBRE_SALIDA = os.path.splitext(nombre)[0] if v == "front" else NOMBRE_SALIDA

if quitar_fondo:
    print("\\n⏳ Quitando fondos ...")
    import rembg, onnxruntime as ort, gc
    if hasattr(ort, "preload_dlls"):
        ort.preload_dlls()                     # usa las librerías CUDA que trae PyTorch
    def nueva_sesion(nombre):
        ses = rembg.new_session(nombre)
        en_gpu = "CUDAExecutionProvider" in ses.inner_session.get_providers()
        return ses, en_gpu
    nombre = "bria-rmbg" if modelo_fondo == "automático" else modelo_fondo
    sesion, en_gpu = nueva_sesion(nombre)
    if nombre == "bria-rmbg" and not en_gpu:
        if modelo_fondo == "automático":
            print("   ⚠️ BRIA no pudo usar la GPU (en CPU necesita ~9 GB de RAM). Usando isnet, más liviano.")
            del sesion; gc.collect()
            nombre = "isnet-general-use"
            sesion, en_gpu = nueva_sesion(nombre)
        else:
            print("   ⚠️ BRIA en CPU usa mucha RAM; si Colab se reinicia, elige 'isnet-general-use'.")
    print(f"   Modelo: {nombre} ({'GPU' if en_gpu else 'CPU'})")
    for v in fotos:
        im = fotos[v].convert("RGB")
        im.thumbnail((1536, 1536))             # fotos de celular muy grandes -> menos memoria
        fotos[v] = rembg.remove(im, session=sesion)
    del sesion; gc.collect()                   # libera memoria para el modelo 3D
    try:
        import torch; torch.cuda.empty_cache()
    except Exception:
        pass
else:
    fotos = {v: im.convert("RGBA") for v, im in fotos.items()}

fig, axs = plt.subplots(1, len(fotos), figsize=(4 * len(fotos), 4), squeeze=False)
for ax, (v, im) in zip(axs[0], fotos.items()):
    fondo = Image.new("RGBA", im.size, (200, 200, 200, 255)); fondo.alpha_composite(im)
    ax.imshow(fondo); ax.set_title(NOMBRES[v], fontsize=9); ax.axis("off")
plt.show()
print("👀 Revisa que cada objeto se vea completo y sin restos de fondo. Si está bien, sigue al paso 4.")
''')

code('''
#@title 4️⃣ Crear el 3D y descargar el .stl { display-mode: "form" }
import time, torch, gc
from hy3dgen.shapegen import Hunyuan3DDiTFlowMatchingPipeline

multivista = len(fotos) > 1
rapida = calidad == "rápida"
if multivista:
    repo, sub = "tencent/Hunyuan3D-2mv", ("hunyuan3d-dit-v2-mv-turbo" if rapida else "hunyuan3d-dit-v2-mv")
else:
    repo, sub = "tencent/Hunyuan3D-2", ("hunyuan3d-dit-v2-0-turbo" if rapida else "hunyuan3d-dit-v2-0")

clave = (repo, sub)
if globals().get("_clave_modelo") != clave:
    globals().pop("pipeline", None); gc.collect(); torch.cuda.empty_cache()
    print(f"⏳ Cargando modelo {repo}/{sub} (la 1ª vez descarga varios GB) ...")
    # Ahorro de RAM: Colab gratis tiene ~12 GB de RAM y el modelo no cabe si se arma
    # en la RAM. Lo creamos directo en la GPU, en 16 bits, y leemos los pesos a la GPU.
    import safetensors.torch as _st
    _carga_original = _st.load_file
    _st.load_file = lambda ruta, device="cpu", **kw: _carga_original(ruta, device="cuda", **kw)
    _dtype_previo = torch.get_default_dtype()
    torch.set_default_dtype(torch.float16)
    try:
        with torch.device("cuda"):
            pipeline = Hunyuan3DDiTFlowMatchingPipeline.from_pretrained(
                repo, subfolder=sub, variant="fp16", use_safetensors=True)
    finally:
        torch.set_default_dtype(_dtype_previo)
        _st.load_file = _carga_original
    gc.collect(); torch.cuda.empty_cache()
    print(f"   Modelo cargado. GPU usada: {torch.cuda.memory_allocated() / 2**30:.1f} GB")
    if rapida:
        pipeline.enable_flashvdm()
    _clave_modelo = clave

print("⏳ Generando la forma 3D ...")
t = time.time()
entrada = fotos if multivista else fotos["front"]
cruda = pipeline(image=entrada,
                 num_inference_steps=5 if rapida else 50,
                 octree_resolution=380,
                 num_chunks=20000,
                 generator=torch.manual_seed(12345),
                 output_type="trimesh")[0]
print(f"   listo en {time.time() - t:.0f}s, {len(cruda.faces):,} triángulos")

print("⏳ Dejándola imprimible ...")
cruda.export(f"/content/{NOMBRE_SALIDA}_cruda.glb")
malla = limpiar(cruda.copy(), suavizado, max_triangulos)
malla = girar(malla, "x90")      # Hunyuan usa Y-arriba; las impresoras usan Z-arriba
malla = girar(malla, rotar)
final = preparar_impresion(malla, altura_mm, corte_base_pct, pedestal_mm)

ruta = f"/content/{NOMBRE_SALIDA}.stl"
final.export(ruta)
resumen(final, ruta)

try:
    from IPython.display import display
    display(final.show())  # visor 3D interactivo (gira con el mouse)
except Exception:
    pass
files.download(ruta)
print("💡 Si la figura sale de lado: cambia 'rotar' en el paso 2, ejecútalo y repite solo el paso 4.")
''')

code('''
#@title 💾 (Opcional) Guardar también en tu Google Drive { display-mode: "form" }
carpeta = "Impresion3D"  #@param {type:"string"}
from google.colab import drive
import shutil
drive.mount("/content/drive")
destino = f"/content/drive/MyDrive/{carpeta}"
os.makedirs(destino, exist_ok=True)
for ext in (".stl", "_cruda.glb"):
    shutil.copy(f"/content/{NOMBRE_SALIDA}{ext}", destino)
print(f"✅ Guardado en Mi unidad/{carpeta}")
''')

nb = {"cells": cells, "metadata": {
        "accelerator": "GPU", "colab": {"gpuType": "T4", "provenance": []},
        "kernelspec": {"display_name": "Python 3", "name": "python3"},
        "language_info": {"name": "python"}},
      "nbformat": 4, "nbformat_minor": 0}
for c in nb["cells"]:
    src = c["source"]
    lines = src.split("\n")
    c["source"] = [l + "\n" for l in lines[:-1]] + [lines[-1]]
json.dump(nb, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("escrito", OUT, len(cells), "celdas")
