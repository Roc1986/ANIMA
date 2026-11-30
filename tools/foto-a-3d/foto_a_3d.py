#!/usr/bin/env python3
"""
foto_a_3d.py - Convierte UNA foto en una figura 3D lista para imprimir (.STL).

Todo corre en tu propio PC, gratis, sin sitios web ni suscripciones.

Pasos que hace:
  1. Quita el fondo de la foto (rembg).
  2. Reconstruye el objeto en 3D con IA (TripoSR, licencia MIT, gratis).
  3. Limpia la malla: borra trozos sueltos, cierra agujeros, suaviza.
  4. La deja imprimible: tamaño real en mm, base plana, malla cerrada (manifold).
  5. Exporta .stl (para imprimir) y .glb con colores (para verla en 3D).

Uso rápido:
    python foto_a_3d.py perro.jpg
    python foto_a_3d.py perro.jpg --altura 120 --detalle 384
    python foto_a_3d.py --desde-malla modelo.obj --altura 80   (solo post-procesado)

Ver LEEME.md para la instalación.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
import types
from pathlib import Path

import numpy as np
import trimesh

AQUI = Path(__file__).resolve().parent
TRIPOSR_DIR = AQUI / "TripoSR"  # el instalador clona el repo aquí


# --------------------------------------------------------------------------
# Utilidades
# --------------------------------------------------------------------------

def paso(msg: str) -> None:
    print(f"\n==> {msg}", flush=True)


def instalar_shim_torchmcubes() -> None:
    """TripoSR usa 'torchmcubes', que hay que compilar (difícil en Windows).
    Lo reemplazamos por marching cubes de scikit-image: mismo resultado,
    sin compilar nada."""
    if "torchmcubes" in sys.modules:
        return
    try:
        import torchmcubes  # noqa: F401  (si ya está instalado, lo usamos)
        return
    except ImportError:
        pass

    import torch
    from skimage.measure import marching_cubes as sk_mc

    def marching_cubes(vol, thresh):
        v = vol.detach().cpu().numpy().astype(np.float32)
        verts, faces, _, _ = sk_mc(v, level=float(thresh))
        # torchmcubes devuelve los vértices en orden (z, y, x); TripoSR los
        # reordena después con [2, 1, 0]. Imitamos ese formato.
        verts = np.ascontiguousarray(verts[:, ::-1])
        return (torch.from_numpy(verts.copy()).float(),
                torch.from_numpy(faces.astype(np.int64)))

    mod = types.ModuleType("torchmcubes")
    mod.marching_cubes = marching_cubes
    sys.modules["torchmcubes"] = mod


# --------------------------------------------------------------------------
# 1 + 2: Foto -> malla 3D con TripoSR
# --------------------------------------------------------------------------

def foto_a_malla(ruta_img: Path, salida: Path, detalle: int,
                 ratio_objeto: float, quitar_fondo: bool,
                 dispositivo: str, chunk: int, umbral: float,
                 modelo_fondo: str) -> trimesh.Trimesh:
    import torch
    from PIL import Image

    if not TRIPOSR_DIR.exists():
        sys.exit(f"No encuentro TripoSR en {TRIPOSR_DIR}.\n"
                 "Ejecuta primero el instalador (instalar.bat / instalar.sh).")
    sys.path.insert(0, str(TRIPOSR_DIR))
    instalar_shim_torchmcubes()

    from tsr.system import TSR
    from tsr.utils import remove_background, resize_foreground

    if dispositivo == "auto":
        dispositivo = "cuda:0" if torch.cuda.is_available() else "cpu"
    print(f"    Usando: {dispositivo}"
          + ("  (sin GPU NVIDIA: funciona, pero tarda unos minutos)"
             if dispositivo == "cpu" else ""))

    paso("Preparando la foto (quitando fondo)")
    img = Image.open(ruta_img)
    if quitar_fondo:
        import rembg
        sesion = rembg.new_session(modelo_fondo)
        img = remove_background(img, sesion)
        img = resize_foreground(img, ratio_objeto)
        arr = np.array(img).astype(np.float32) / 255.0
        arr = arr[:, :, :3] * arr[:, :, 3:4] + (1 - arr[:, :, 3:4]) * 0.5
        img = Image.fromarray((arr * 255.0).astype(np.uint8))
    else:
        img = img.convert("RGB")
    img.save(salida / "entrada_procesada.png")
    print(f"    Revisa {salida / 'entrada_procesada.png'}: el objeto debe verse "
          "solo, sobre fondo gris.")

    paso("Cargando modelo de IA TripoSR (la 1a vez descarga ~1.7 GB)")
    modelo = TSR.from_pretrained("stabilityai/TripoSR",
                                 config_name="config.yaml",
                                 weight_name="model.ckpt")
    modelo.renderer.set_chunk_size(chunk)
    modelo.to(dispositivo)

    paso("Reconstruyendo en 3D")
    t = time.time()
    with torch.no_grad():
        codigos = modelo([img], device=dispositivo)
    print(f"    listo en {time.time() - t:.1f}s")

    paso(f"Extrayendo superficie (detalle {detalle}^3)")
    t = time.time()
    malla = modelo.extract_mesh(codigos, True, resolution=detalle,
                                threshold=umbral)[0]
    print(f"    {len(malla.faces):,} triángulos en {time.time() - t:.1f}s")
    return malla


# --------------------------------------------------------------------------
# 3 + 4: Limpieza y preparación para imprimir
# --------------------------------------------------------------------------

def reducir(malla: trimesh.Trimesh, max_triangulos: int) -> trimesh.Trimesh:
    """Baja la cantidad de triángulos (archivo más liviano) sin perder detalle visible."""
    if not max_triangulos or len(malla.faces) <= max_triangulos:
        return malla
    antes = len(malla.faces)
    try:
        malla = malla.simplify_quadric_decimation(face_count=int(max_triangulos))
        print(f"    Triángulos: {antes:,} -> {len(malla.faces):,}")
    except Exception as e:
        print(f"    (no se pudo reducir: {e})")
    return malla


def limpiar(malla: trimesh.Trimesh, suavizado: int,
            max_triangulos: int = 0) -> trimesh.Trimesh:
    paso("Limpiando la malla")
    malla.merge_vertices()
    malla.update_faces(malla.nondegenerate_faces())
    malla.update_faces(malla.unique_faces())
    malla.remove_unreferenced_vertices()

    # Quitar "basura" flotante: nos quedamos con las piezas grandes
    piezas = malla.split(only_watertight=False)
    if len(piezas) > 1:
        mayor = max(len(p.faces) for p in piezas)
        piezas = [p for p in piezas if len(p.faces) >= 0.05 * mayor]
        print(f"    {len(piezas)} pieza(s) conservada(s), trozos sueltos eliminados")
        malla = trimesh.util.concatenate(piezas)

    trimesh.repair.fill_holes(malla)
    trimesh.repair.fix_normals(malla)

    if suavizado > 0:
        # Taubin suaviza el "escalonado" sin encoger la figura
        trimesh.smoothing.filter_taubin(malla, lamb=0.5, nu=-0.53,
                                        iterations=suavizado)
    return reducir(malla, max_triangulos)


def girar(malla: trimesh.Trimesh, rot: str) -> trimesh.Trimesh:
    """rot: p.ej. 'x90', 'y-90', 'z180', o varios separados por coma."""
    if not rot:
        return malla
    for parte in rot.split(","):
        parte = parte.strip().lower()
        eje = {"x": [1, 0, 0], "y": [0, 1, 0], "z": [0, 0, 1]}[parte[0]]
        ang = np.radians(float(parte[1:]))
        malla.apply_transform(trimesh.transformations.rotation_matrix(ang, eje))
    return malla


def a_manifold(malla: trimesh.Trimesh):
    import manifold3d as m3d
    mesh = m3d.Mesh(vert_properties=np.asarray(malla.vertices, np.float32),
                    tri_verts=np.asarray(malla.faces, np.uint32))
    man = m3d.Manifold(mesh)
    if man.status() != m3d.Error.NoError or man.is_empty():
        return None
    return man


def de_manifold(man) -> trimesh.Trimesh:
    m = man.to_mesh()
    return trimesh.Trimesh(vertices=m.vert_properties[:, :3],
                           faces=m.tri_verts, process=True)


def preparar_impresion(malla: trimesh.Trimesh, altura_mm: float,
                       corte_base_pct: float, base_mm: float,
                       margen_base_mm: float) -> trimesh.Trimesh:
    paso("Preparando para imprimir")

    # Escalar a la altura deseada (eje Z = arriba, estándar de los slicers)
    alto = malla.extents[2]
    malla.apply_scale(altura_mm / alto)

    # Centrar en X/Y y apoyar en Z=0
    b = malla.bounds
    malla.apply_translation([-(b[0, 0] + b[1, 0]) / 2,
                             -(b[0, 1] + b[1, 1]) / 2,
                             -b[0, 2]])

    man = a_manifold(malla)
    if man is None:
        # Malla con defectos: la reconstruimos como volumen cerrado
        print("    La malla tiene defectos; reconstruyendo como sólido cerrado...")
        paso_vox = max(malla.extents) / 300
        vox = malla.voxelized(paso_vox).fill()
        malla = vox.marching_cubes
        malla.apply_transform(vox.transform)
        trimesh.smoothing.filter_taubin(malla, iterations=5)
        b = malla.bounds
        malla.apply_translation([0, 0, -b[0, 2]])
        man = a_manifold(malla)

    if man is None:
        print("    AVISO: no se pudo cerrar la malla. Se exporta igual; el "
              "slicer (Cura/PrusaSlicer/Bambu) suele repararla solo.")
        return malla

    import manifold3d as m3d

    # Cortar un poquito de abajo para que quede una base plana y estable
    if corte_base_pct > 0:
        z_corte = altura_mm * corte_base_pct / 100.0
        man = man.trim_by_plane((0.0, 0.0, 1.0), z_corte)
        man = man.translate((0.0, 0.0, -z_corte))
        print(f"    Base aplanada (corte de {z_corte:.1f} mm)")

    # Opcional: añadir un disco/pedestal debajo
    if base_mm > 0:
        mn, mx = man.bounding_box()[:3], man.bounding_box()[3:]
        radio = max(mx[0] - mn[0], mx[1] - mn[1]) / 2 + margen_base_mm
        cx, cy = (mn[0] + mx[0]) / 2, (mn[1] + mx[1]) / 2
        disco = m3d.Manifold.cylinder(base_mm, radio, radio, 128)
        disco = disco.translate((cx, cy, -base_mm + 0.01))
        man = (man + disco).translate((0.0, 0.0, base_mm - 0.01))
        print(f"    Pedestal añadido: {base_mm} mm de alto, Ø {2 * radio:.0f} mm")

    final = de_manifold(man)
    return final


def transferir_colores(origen: trimesh.Trimesh, destino: trimesh.Trimesh):
    """Copia los colores de vértice de la malla original a la final
    (por vecino más cercano) para el .glb de vista previa."""
    try:
        cols = origen.visual.vertex_colors
        if cols is None or len(cols) != len(origen.vertices):
            return destino
        from scipy.spatial import cKDTree
        _, idx = cKDTree(origen.vertices).query(destino.vertices)
        destino.visual.vertex_colors = cols[idx]
    except Exception:
        pass
    return destino


# --------------------------------------------------------------------------
# Programa principal
# --------------------------------------------------------------------------

def main() -> None:
    ap = argparse.ArgumentParser(
        description="Convierte una foto en una figura 3D imprimible (.stl).",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    ap.add_argument("imagen", nargs="?", help="Foto del objeto (jpg, png, webp)")
    ap.add_argument("--desde-malla", help="En vez de foto, post-procesar una "
                    "malla existente (.obj/.glb/.ply/.stl)")
    ap.add_argument("-o", "--salida", default="salida",
                    help="Carpeta donde guardar los resultados")
    ap.add_argument("--altura", type=float, default=100.0,
                    help="Altura final de la figura en milímetros")
    ap.add_argument("--detalle", type=int, default=320,
                    help="Resolución 3D (256=rápido, 384-512=más detalle, más RAM)")
    ap.add_argument("--suavizado", type=int, default=2,
                    help="Suavizado: 0-2 rasgos marcados, 5-15 superficie lisa")
    ap.add_argument("--max-triangulos", type=int, default=300000,
                    help="Límite de triángulos para un archivo liviano (0 = sin límite)")
    ap.add_argument("--corte-base", type=float, default=2.0,
                    help="%% de la altura a recortar abajo para base plana (0 = no)")
    ap.add_argument("--pedestal", type=float, default=0.0,
                    help="Añadir un disco de este alto en mm debajo (0 = no)")
    ap.add_argument("--margen-pedestal", type=float, default=5.0,
                    help="Cuánto sobresale el pedestal alrededor, en mm")
    ap.add_argument("--rotar", default="",
                    help="Rotar antes de imprimir, ej: 'x90' o 'x-90,z180'")
    ap.add_argument("--ratio-objeto", type=float, default=0.85,
                    help="Cuánto ocupa el objeto en la imagen tras recortar")
    ap.add_argument("--sin-quitar-fondo", action="store_true",
                    help="No quitar fondo (si ya es PNG con transparencia/limpio)")
    ap.add_argument("--modelo-fondo", default="bria-rmbg",
                    help="Modelo para quitar fondo: bria-rmbg (mejor, ~1 GB) "
                    "o u2net (ligero, ~170 MB, puede comerse partes)")
    ap.add_argument("--umbral", type=float, default=25.0,
                    help="Umbral de densidad (más bajo = figura más 'gorda')")
    ap.add_argument("--dispositivo", default="auto",
                    help="auto, cpu o cuda:0")
    ap.add_argument("--chunk", type=int, default=8192,
                    help="Bájalo (ej. 2048) si te quedas sin memoria de GPU")
    args = ap.parse_args()

    if not args.imagen and not args.desde_malla:
        ap.error("indica una imagen o --desde-malla")

    fuente = Path(args.desde_malla or args.imagen)
    if not fuente.exists():
        sys.exit(f"No existe el archivo: {fuente}")

    salida = Path(args.salida) / fuente.stem
    salida.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    if args.desde_malla:
        paso(f"Cargando malla {fuente}")
        cruda = trimesh.load(fuente, force="mesh")
    else:
        cruda = foto_a_malla(fuente, salida, args.detalle, args.ratio_objeto,
                             not args.sin_quitar_fondo, args.dispositivo,
                             args.chunk, args.umbral, args.modelo_fondo)
        cruda.export(salida / "malla_cruda.glb")

    original = cruda.copy()
    malla = limpiar(cruda, args.suavizado, args.max_triangulos)
    malla = girar(malla, args.rotar)
    original = girar(original, args.rotar)

    # Guardamos escala/posición de la malla original para alinear colores
    escala = args.altura / malla.extents[2]
    final = preparar_impresion(malla, args.altura, args.corte_base,
                               args.pedestal, args.margen_pedestal)

    paso("Exportando")
    stl = salida / f"{fuente.stem}.stl"
    final.export(stl)

    # Vista previa con colores (alineada a la malla final)
    original.apply_scale(escala)
    ob, fb = original.bounds, final.bounds
    original.apply_translation([(fb[0, 0] + fb[1, 0]) / 2 - (ob[0, 0] + ob[1, 0]) / 2,
                                (fb[0, 1] + fb[1, 1]) / 2 - (ob[0, 1] + ob[1, 1]) / 2,
                                fb[1, 2] - ob[1, 2]])
    color = transferir_colores(original, final.copy())
    color.export(salida / f"{fuente.stem}_color.glb")
    color.export(salida / f"{fuente.stem}_color.ply")

    ext = final.extents
    print(f"""
------------------------------------------------------------
 LISTO en {time.time() - t0:.0f}s
   Imprimir : {stl}
   Ver 3D   : {salida / (fuente.stem + '_color.glb')}
   Tamaño   : {ext[0]:.1f} x {ext[1]:.1f} x {ext[2]:.1f} mm (ancho x fondo x alto)
   Triáng.  : {len(final.faces):,}
   Cerrada  : {'sí' if final.is_watertight else 'no (el slicer la reparará)'}
   Volumen  : {final.volume / 1000:.1f} cm³ (aprox. {final.volume / 1000 * 1.24:.0f} g de PLA al 100%)
------------------------------------------------------------
Consejo: si la figura sale acostada o de lado, repite con --rotar x90 (o x-90).
""")


if __name__ == "__main__":
    main()
