@echo off
REM ==== Espera 10 segundos para que cargue la red ====
timeout /t 10 /nobreak >nul

REM ==== Ir al directorio del servidor ====
cd /d "C:\Users\simon\LiveStreamVR"  :: 🔸CAMBIA esta ruta

REM ==== Activar entorno virtual (solo si usas venv) ====
REM call venv\Scripts\activate

REM ==== Ejecutar el servidor Flask ====
python main.py

REM ==== Mantener la ventana abierta (por si se cierra el server) ====
pause
