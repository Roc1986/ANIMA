@echo off
REM ============================================================
REM  Instalador de "foto a 3D" para Windows
REM  Requisitos: Python 3.10-3.13 y Git instalados
REM ============================================================
setlocal
cd /d "%~dp0"

where python >nul 2>nul || (echo [ERROR] No encuentro Python. Instalalo desde https://www.python.org y marca "Add to PATH". & pause & exit /b 1)
where git >nul 2>nul || (echo [ERROR] No encuentro Git. Instalalo desde https://git-scm.com & pause & exit /b 1)

echo.
echo [1/4] Creando entorno virtual en .venv ...
if not exist .venv python -m venv .venv || (echo [ERROR] No se pudo crear el entorno & pause & exit /b 1)
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip

echo.
echo [2/4] Instalando PyTorch ...
where nvidia-smi >nul 2>nul
if %errorlevel%==0 (
    echo     GPU NVIDIA detectada: instalando version CUDA, rapida
    pip install torch --index-url https://download.pytorch.org/whl/cu128
) else (
    echo     Sin GPU NVIDIA: instalando version CPU, funciona pero mas lenta
    pip install torch --index-url https://download.pytorch.org/whl/cpu
)
if errorlevel 1 (echo [ERROR] Fallo la instalacion de PyTorch & pause & exit /b 1)

echo.
echo [3/4] Instalando el resto de librerias ...
pip install -r requirements.txt || (echo [ERROR] Fallo pip install & pause & exit /b 1)

echo.
echo [4/4] Descargando TripoSR, el modelo de IA de foto a 3D, licencia MIT ...
if not exist TripoSR (
    git clone https://github.com/VAST-AI-Research/TripoSR.git TripoSR
    git -C TripoSR checkout 107cefdc244c39106fa830359024f6a2f1c78871
)

echo.
echo ============================================================
echo  LISTO. Para convertir una foto:
echo    - Arrastra la foto encima de convertir.bat
echo    - o en esta ventana:  convertir.bat mifoto.jpg --altura 120
echo ============================================================
pause
