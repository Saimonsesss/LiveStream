# MallPlazaSuite

Unifica 3 aplicaciones en un solo servidor y muestra un menú bajo el logo de Mall Plaza para elegir cada una.

## Estructura
- `ferrari/` → contiene **EventoFerrari** (LiveTimingSender original, sin refactor).
- `stream/` → contiene **ServidorTimeLiveStream** original.
- `stream_ms/` → contiene **ServidorTimeLiveStreamMS** original.
- `main.py` → servidor principal que monta las 3 apps con `DispatcherMiddleware`.
- `templates/shell.html` → página principal con el **logo + menú** y un **iframe**.
- `static/logo-mall-plaza.svg` → logo placeholder (reemplázalo por el oficial).

## Cómo ejecutar
```bash
pip install -r requirements.txt
python main.py
```
Luego abre: http://localhost:5050

En el menú (click al logo) verás:
- Ferrari · Live Timing → `/ferrari_app/`
- Time Live Stream → `/stream_app/`
- Time Live Stream · MS → `/stream_ms_app/`

> El iframe carga cada app dentro del shell. Si prefieres navegación directa, abre los enlaces en nueva pestaña o quita el iframe y usa navegación normal.
