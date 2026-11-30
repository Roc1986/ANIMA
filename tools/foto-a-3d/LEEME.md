# Foto a 3D: tu convertidor personal de imagen a STL

Convierte **una foto** en una **figura 3D lista para imprimir** (`.stl`),
gratis y sin sitios web de pago.

## ⭐ Opción recomendada: Google Colab (1 a 4 fotos, sin instalar nada)

[![Abrir en Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/Roc1986/ANIMA/blob/claude/gracious-cannon-wxac35/tools/foto-a-3d/Foto_a_3D_Colab.ipynb)

1. Abre el enlace de arriba (necesitas una cuenta de Google).
2. Menú **Entorno de ejecución → Cambiar tipo de entorno de ejecución → T4 GPU**.
3. Ejecuta las celdas en orden con ▶️: preparar, funciones, opciones, subir fotos y crear 3D.
4. Al final se descarga solo el `.stl`.

- Usa **Hunyuan3D-2** con 1 foto y **Hunyuan3D-2mv** con varias (frente, costados y espalda), con la GPU gratis de Google.
- Para guardar tu propia copia: **Archivo → Guardar una copia en Drive**.
- La licencia de Hunyuan3D permite usarlo fuera de la UE, el Reino Unido y Corea del Sur.
- Colab gratis tiene límites de uso diario: si no hay GPU disponible, prueba más tarde.

---

## Opción sin internet: en tu PC (solo 1 foto)

Recomendable solo si tienes una tarjeta NVIDIA. Sin ella funciona, pero tarda varios minutos.

| Paso | Herramienta | Licencia |
|---|---|---|
| Quitar el fondo | [rembg](https://github.com/danielgatis/rembg) (modelo BRIA RMBG o u2net) | MIT (BRIA: solo uso no comercial) |
| Foto → 3D con IA | [TripoSR](https://github.com/VAST-AI-Research/TripoSR) | MIT |
| Reparar y preparar la malla | trimesh + manifold3d | MIT / Apache |

## Requisitos

- **Windows 10/11**, Linux o macOS
- **Python 3.10 a 3.13**: <https://www.python.org> (en Windows, marca *"Add Python to PATH"*)
- **Git**: <https://git-scm.com>
- **Disco:** unos 6 GB libres (librerías y modelos de IA)
- **Recomendado:** tarjeta NVIDIA con 6 GB de VRAM o más. Sin GPU también funciona, pero tarda varios minutos por foto.

## Instalación (una sola vez)

En Windows, haz doble clic en **`instalar.bat`**.

En Linux o macOS:

```bash
bash instalar.sh
```

La primera conversión descarga unos 1,7 GB del modelo TripoSR y unos 1 GB del modelo
para quitar fondos. Después funciona sin internet.

## Uso

En Windows, **arrastra tu foto encima de `convertir.bat`**. Para elegir opciones,
usa la consola:

```bat
convertir.bat perro.jpg --altura 120
```

En Linux o macOS:

```bash
.venv/bin/python foto_a_3d.py perro.jpg --altura 120
```

Los resultados quedan en `salida/<nombre-foto>/`:

| Archivo | Para qué sirve |
|---|---|
| `perro.stl` | **Para imprimir**. Ábrelo en Cura, PrusaSlicer, Bambu Studio u Orca. |
| `perro_color.glb` | Vista 3D con colores (se abre en el Visor 3D de Windows o en <https://gltf-viewer.donmccurdy.com>) |
| `perro_color.ply` | La misma figura con colores, para impresoras multicolor o para pintarla de referencia |
| `entrada_procesada.png` | La foto sin fondo que vio la IA. **Revísala si el resultado sale raro.** |
| `malla_cruda.glb` | Lo que generó la IA, sin limpiar |

## Opciones útiles

| Opción | Qué hace | Por defecto |
|---|---|---|
| `--altura 120` | Altura final en mm, sin contar el pedestal | 100 |
| `--detalle 384` | Más detalle (256 = rápido, 512 = máximo, usa mucha RAM) | 320 |
| `--suavizado 10` | Superficie más lisa (0-2 = rasgos más marcados) | 2 |
| `--max-triangulos 500000` | Límite de triángulos del archivo (0 = sin límite) | 300000 |
| `--pedestal 4` | Añade un disco de 4 mm debajo | no |
| `--corte-base 3` | Recorta un 3 % de abajo para que apoye plano | 2 |
| `--rotar x90` | Gira la figura si sale acostada (`x-90`, `y90`, `z180`…) | — |
| `--modelo-fondo u2net` | Quitafondos ligero (descarga menos, pero puede comerse partes) | bria-rmbg |
| `--umbral 15` | Engorda la figura si salen partes finas rotas o con huecos | 25 |
| `--chunk 2048` | Úsalo si da error de memoria en la GPU | 8192 |
| `--desde-malla x.obj` | Solo repara y prepara una malla que ya tengas | — |

Ejemplo completo:

```bat
convertir.bat perro.jpg --altura 120 --detalle 384 --pedestal 3 --suavizado 15
```

## Consejos para que salga mejor

1. **Una sola foto, el objeto entero y bien iluminado**, de frente o a ¾ (como la del perro).
2. Funciona mejor con **fondo liso**, y que **no haya otros objetos** tapando partes de la figura.
3. La IA **inventa la parte de atrás** que no ve, así que la espalda sale más simple que el frente. Es normal en todas las herramientas de una sola foto, incluidas las de pago.
4. Si una pata o la cola salen finas o rotas, prueba con `--umbral 15` y `--detalle 384`.
5. En el slicer, activa **soportes** para las partes que quedan en el aire (cabeza, orejas, cola).
6. Los colores no se imprimen en una impresora de un solo filamento. El `.glb` te sirve de guía para pintar la figura.

## Problemas comunes

| Mensaje | Solución |
|---|---|
| `No encuentro TripoSR` | Ejecuta `instalar.bat` |
| `CUDA out of memory` | Usa `--chunk 2048 --detalle 256` |
| Muy lento | No tienes GPU NVIDIA o se instaló PyTorch en versión CPU. Es normal, espera. |
| La figura sale de lado | Usa `--rotar x90` o `--rotar x-90` |
| El fondo no se quitó bien | Recorta la foto antes, o usa un PNG ya sin fondo con `--sin-quitar-fondo` |

## ¿Quieres más calidad?

Esta herramienta usa TripoSR porque es ligero (6 GB de VRAM) y tiene licencia MIT.
Hay modelos gratuitos más nuevos y con más detalle, por ejemplo **TRELLIS** (Microsoft) o
**Hunyuan3D-2** (Tencent), pero necesitan GPU de 12 a 24 GB y son más difíciles de instalar.
La parte de reparación y preparación (`--desde-malla`) sirve con la salida de cualquiera de ellos.
