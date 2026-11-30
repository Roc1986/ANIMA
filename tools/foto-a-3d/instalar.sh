#!/usr/bin/env bash
# Instalador de "foto a 3D" para Linux / macOS
set -euo pipefail
cd "$(dirname "$0")"

python3 -m venv .venv
. .venv/bin/activate
pip install --upgrade pip

if command -v nvidia-smi >/dev/null 2>&1; then
  echo "GPU NVIDIA detectada: instalando PyTorch con CUDA"
  pip install torch --index-url https://download.pytorch.org/whl/cu128
else
  echo "Sin GPU NVIDIA: instalando PyTorch estándar (CPU / Apple)"
  pip install torch
fi

pip install -r requirements.txt

if [ ! -d TripoSR ]; then
  git clone https://github.com/VAST-AI-Research/TripoSR.git TripoSR
  git -C TripoSR checkout 107cefdc244c39106fa830359024f6a2f1c78871
fi

echo
echo "LISTO. Uso:  .venv/bin/python foto_a_3d.py mifoto.jpg --altura 120"
