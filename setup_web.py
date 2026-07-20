#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Asistente de configuracion de Memento como formulario web.

Sirve un formulario HTML en http://127.0.0.1:8877 (configurable con las
variables de entorno HOST y PORT) usando unicamente la biblioteca estandar
de Python (http.server). Al enviarlo con exito, escribe el archivo .env
en el directorio actual y el servidor se apaga solo.
"""

import html
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8877"))
ENV_PATH = os.path.join(os.getcwd(), ".env")

CSS = """
  * { box-sizing: border-box; }
  body {
    font-family: -apple-system, "Segoe UI", Roboto, Arial, sans-serif;
    background: #f2f3f5;
    color: #222;
    margin: 0;
    padding: 24px 12px;
  }
  .tarjeta {
    max-width: 480px;
    margin: 0 auto;
    background: #ffffff;
    border-radius: 10px;
    padding: 28px 24px;
    box-shadow: 0 2px 10px rgba(0, 0, 0, 0.08);
  }
  h1 { font-size: 1.4rem; margin-top: 0; }
  p.ayuda { color: #555; font-size: 0.9rem; }
  .campo { margin-bottom: 18px; }
  label { display: block; font-weight: 600; margin-bottom: 4px; font-size: 0.92rem; }
  .pista { color: #666; font-size: 0.82rem; margin-top: 3px; }
  input[type="text"] {
    width: 100%;
    padding: 9px 10px;
    border: 1px solid #ccc;
    border-radius: 6px;
    font-size: 0.95rem;
  }
  .opcion { font-weight: normal; display: flex; align-items: center; gap: 6px; margin-bottom: 4px; }
  button {
    width: 100%;
    padding: 11px;
    background: #2f7fe0;
    color: #fff;
    border: none;
    border-radius: 6px;
    font-size: 1rem;
    cursor: pointer;
    margin-top: 8px;
  }
  button:hover { background: #2568bd; }
  .error {
    background: #fdecea;
    border: 1px solid #f3c0ba;
    color: #7a1d13;
    border-radius: 6px;
    padding: 10px 14px;
    margin-bottom: 18px;
    font-size: 0.9rem;
  }
  .error ul { margin: 6px 0 0 18px; padding: 0; }
  .exito {
    background: #e9f7ef;
    border: 1px solid #b7e4c7;
    color: #1e5631;
    border-radius: 6px;
    padding: 10px 14px;
    margin-bottom: 18px;
  }
  code {
    background: #f0f0f0;
    padding: 1px 5px;
    border-radius: 4px;
  }
"""


def pagina(titulo, cuerpo_html):
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{titulo}</title>
<style>{CSS}</style>
</head>
<body>
<div class="tarjeta">
{cuerpo_html}
</div>
</body>
</html>"""


def formatear_valor(valor):
    """Envuelve el valor en comillas dobles solo si contiene espacios."""
    if " " in valor:
        return f'"{valor}"'
    return valor


def escribir_env(valores):
    lineas = [f"{clave}={formatear_valor(valor)}" for clave, valor in valores.items()]
    contenido = "\n".join(lineas) + "\n"
    with open(ENV_PATH, "w", encoding="utf-8") as archivo:
        archivo.write(contenido)


def enmascarar_token(token):
    if len(token) <= 6:
        return token + "..."
    return token[:6] + "..."


def render_formulario(errores=None, valores=None):
    errores = errores or []
    valores = valores or {
        "token": "",
        "admin_id": "",
        "timezone": "",
        "bot_name": "Memento",
        "enable_voice": False,
        "access_mode": "private",
    }

    if errores:
        items = "".join(f"<li>{html.escape(e)}</li>" for e in errores)
        bloque_errores = f'<div class="error"><strong>Revisa esto:</strong><ul>{items}</ul></div>'
    else:
        bloque_errores = ""

    voice_checked = "checked" if valores.get("enable_voice") else ""
    priv_checked = "checked" if valores.get("access_mode", "private") != "open" else ""
    open_checked = "checked" if valores.get("access_mode") == "open" else ""

    cuerpo = f"""
<h1>Configuracion de Memento</h1>
<p class="ayuda">Completa estos datos para generar el archivo .env del bot.</p>
{bloque_errores}
<form method="post" action="/">
  <div class="campo">
    <label for="token">Token del bot (TELEGRAM_BOT_TOKEN)</label>
    <input type="text" id="token" name="token" value="{html.escape(valores.get('token', ''))}"
           placeholder="123456789:AAExampleToken">
    <div class="pista">
      Consiguelo hablando con @BotFather en Telegram: enviale /newbot y sigue los pasos.
    </div>
  </div>

  <div class="campo">
    <label for="admin_id">Tu ID de Telegram (ADMIN_USER_ID)</label>
    <input type="text" id="admin_id" name="admin_id" value="{html.escape(valores.get('admin_id', ''))}"
           placeholder="123456789">
    <div class="pista">Solo numeros. Obtenlo hablando con @userinfobot en Telegram.</div>
  </div>

  <div class="campo">
    <label for="timezone">Zona horaria (TIMEZONE)</label>
    <input type="text" id="timezone" name="timezone" value="{html.escape(valores.get('timezone', ''))}"
           placeholder="America/Mexico_City">
    <div class="pista">Nombre de zona horaria IANA, ej: America/Bogota, Europe/Madrid.</div>
  </div>

  <div class="campo">
    <label for="bot_name">Nombre del bot (BOT_NAME)</label>
    <input type="text" id="bot_name" name="bot_name" value="{html.escape(valores.get('bot_name') or 'Memento')}"
           placeholder="Memento">
    <div class="pista">Como se llamara el bot en los textos que muestra. Por defecto: Memento.</div>
  </div>

  <div class="campo">
    <label class="opcion">
      <input type="checkbox" name="enable_voice" {voice_checked}>
      Activar notas de voz (ENABLE_VOICE)
    </label>
    <div class="pista">Requiere ffmpeg instalado y las dependencias de requirements-voice.txt.</div>
  </div>

  <div class="campo">
    <label>Modo de acceso (ACCESS_MODE)</label>
    <label class="opcion">
      <input type="radio" name="access_mode" value="private" {priv_checked}>
      Privado (recomendado) - solo el admin puede usar el bot
    </label>
    <label class="opcion">
      <input type="radio" name="access_mode" value="open" {open_checked}>
      Abierto - cualquier persona puede usar el bot
    </label>
  </div>

  <button type="submit">Guardar y crear .env</button>
</form>
"""
    return pagina("Configuracion de Memento", cuerpo)


def render_exito(token, admin_id, tz, bot_name, access_mode, enable_voice):
    cuerpo = f"""
<h1>Listo!</h1>
<div class="exito">Se creo el archivo <code>.env</code> correctamente.</div>
<ul>
  <li><strong>TELEGRAM_BOT_TOKEN:</strong> {html.escape(enmascarar_token(token))}</li>
  <li><strong>ADMIN_USER_ID:</strong> {html.escape(admin_id)}</li>
  <li><strong>BOT_NAME:</strong> {html.escape(bot_name)}</li>
  <li><strong>TIMEZONE:</strong> {html.escape(tz)}</li>
  <li><strong>ACCESS_MODE:</strong> {html.escape(access_mode)}</li>
  <li><strong>ENABLE_VOICE:</strong> {"true" if enable_voice else "false"}</li>
</ul>
<p>Proximos pasos: corre <code>./install.sh</code> o <code>python main.py</code>.</p>
<p class="ayuda">Este servidor de configuracion se apaga solo en unos segundos. Ya puedes cerrar esta pestana.</p>
"""
    return pagina("Configuracion de Memento - Listo", cuerpo)


class ManejadorSetup(BaseHTTPRequestHandler):
    def log_message(self, formato, *args):
        pass  # silencia el log por defecto en stderr

    def _enviar_html(self, contenido, codigo=200):
        cuerpo = contenido.encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def do_GET(self):
        if self.path != "/":
            self._enviar_html("<h1>No encontrado</h1>", codigo=404)
            return
        self._enviar_html(render_formulario())

    def do_POST(self):
        if self.path != "/":
            self._enviar_html("<h1>No encontrado</h1>", codigo=404)
            return

        largo = int(self.headers.get("Content-Length", 0) or 0)
        cuerpo_bytes = self.rfile.read(largo) if largo > 0 else b""
        datos = parse_qs(cuerpo_bytes.decode("utf-8"), keep_blank_values=True)

        def obtener(campo):
            valor = datos.get(campo, [""])[0]
            # Se quitan saltos de linea para no poder inyectar variables extra en el .env
            return valor.replace("\r", "").replace("\n", "").strip()

        token = obtener("token")
        admin_id = obtener("admin_id")
        tz = obtener("timezone")
        bot_name = obtener("bot_name") or "Memento"
        enable_voice = "enable_voice" in datos
        access_mode = obtener("access_mode")
        if access_mode not in ("private", "open"):
            access_mode = "private"

        errores = []
        if not token or ":" not in token:
            errores.append("El token no parece valido: no puede estar vacio y debe contener ':'.")
        if not admin_id.isdigit():
            errores.append("El ID de administrador debe contener solo numeros.")
        if not tz:
            errores.append("La zona horaria no puede estar vacia.")
        else:
            try:
                ZoneInfo(tz)
            except (ZoneInfoNotFoundError, ValueError, KeyError):
                errores.append(f"'{tz}' no es una zona horaria IANA valida (ej: America/Mexico_City).")

        if errores:
            valores_repuestos = {
                "token": token,
                "admin_id": admin_id,
                "timezone": tz,
                "bot_name": bot_name,
                "enable_voice": enable_voice,
                "access_mode": access_mode,
            }
            self._enviar_html(render_formulario(errores, valores_repuestos), codigo=400)
            return

        valores = {
            "TELEGRAM_BOT_TOKEN": token,
            "ADMIN_USER_ID": admin_id,
            "BOT_NAME": bot_name,
            "TIMEZONE": tz,
            "ACCESS_MODE": access_mode,
            "ENABLE_VOICE": "true" if enable_voice else "false",
        }
        escribir_env(valores)

        self._enviar_html(render_exito(token, admin_id, tz, bot_name, access_mode, enable_voice))

        # shutdown() no se puede llamar desde el mismo hilo que atiende la peticion,
        # por eso se dispara desde un hilo aparte con un pequeno retraso.
        threading.Timer(1.0, self.server.shutdown).start()


def main():
    servidor = HTTPServer((HOST, PORT), ManejadorSetup)
    print("=" * 50)
    print("  Configuracion de Memento (formulario web)")
    print("=" * 50)
    print(f"Abre esto en tu navegador: http://{HOST}:{PORT}")
    print()
    print("Si estas en un servidor remoto por SSH y no quieres exponer el puerto")
    print("publicamente, crea un tunel desde tu maquina local con:")
    print(f"  ssh -L {PORT}:localhost:{PORT} usuario@host")
    print(f"y luego abre http://localhost:{PORT} en tu navegador local.")
    print()
    print("Esperando a que completes el formulario... (Ctrl+C para cancelar)")
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        servidor.server_close()
    print("Servidor detenido.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(1)
