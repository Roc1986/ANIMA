@echo off
REM Arrastra una foto encima de este archivo, o usa: convertir.bat foto.jpg [opciones]
setlocal
cd /d "%~dp0"
if "%~1"=="" (
    echo Arrastra una foto encima de convertir.bat
    echo o escribe: convertir.bat foto.jpg --altura 120
    pause & exit /b 1
)
if not exist .venv (echo Primero ejecuta instalar.bat & pause & exit /b 1)
call .venv\Scripts\activate.bat
python foto_a_3d.py %*
echo.
echo Resultados en la carpeta "salida".
start "" "%~dp0salida"
pause
