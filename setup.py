#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Asistente de configuracion interactivo para Memento.

Hace las preguntas necesarias por terminal y genera un archivo .env
en el directorio actual. No usa dependencias externas, solo la
biblioteca estandar de Python.
"""

import os
import sys
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ENV_PATH = os.path.join(os.getcwd(), ".env")


def separador():
    print("-" * 50)


def confirmar_sobrescritura():
    """Si ya existe un .env, pregunta si se quiere sobrescribir."""
    if not os.path.exists(ENV_PATH):
        return
    respuesta = input(
        "Ya existe un archivo .env en este directorio. ¿Sobrescribirlo? (s/N): "
    ).strip().lower()
    if respuesta not in ("s", "si", "sí"):
        print("No se modifico nada. Saliendo.")
        sys.exit(0)


def pedir_token():
    print()
    print("Paso 1 de 6: Token del bot de Telegram")
    separador()
    print("¿Como conseguirlo?")
    print("  1. Abre Telegram y busca a @BotFather")
    print("  2. Enviale el comando /newbot")
    print("  3. Sigue los pasos que te vaya pidiendo (nombre y usuario del bot)")
    print("  4. Copia el token que te entregue al final")
    print()
    while True:
        token = input("Pega aqui tu TELEGRAM_BOT_TOKEN: ").strip()
        if token and ":" in token:
            return token
        print("Eso no parece un token valido (no puede estar vacio y debe contener ':'). Intenta de nuevo.")
        print()


def pedir_admin_id():
    print()
    print("Paso 2 de 6: ID de administrador")
    separador()
    print("Es tu ID numerico de Telegram (no tu @usuario ni tu nombre).")
    print("Para obtenerlo, hablale a @userinfobot en Telegram y te lo va a mostrar.")
    print()
    while True:
        admin_id = input("Tu ADMIN_USER_ID: ").strip()
        if admin_id.isdigit():
            return admin_id
        print("Eso no son solo numeros. Debe ser tu ID numerico de Telegram. Intenta de nuevo.")
        print()


def pedir_timezone():
    print()
    print("Paso 3 de 6: Zona horaria")
    separador()
    print("Debe ser un nombre de zona horaria IANA. Ejemplos:")
    print("  America/Mexico_City, America/Bogota, America/Argentina/Buenos_Aires, Europe/Madrid")
    print()
    while True:
        tz = input("Tu TIMEZONE: ").strip()
        try:
            ZoneInfo(tz)
            return tz
        except (ZoneInfoNotFoundError, ValueError, KeyError):
            print(f"'{tz}' no es una zona horaria IANA valida. Intenta de nuevo.")
            print()


def pedir_bot_name():
    print()
    print("Paso 4 de 6: Nombre del bot")
    separador()
    nombre = input(
        "¿Que nombre vera la gente en los textos del bot? [Memento]: "
    ).strip()
    return nombre or "Memento"


def pedir_enable_voice():
    print()
    print("Paso 5 de 6: Notas de voz")
    separador()
    respuesta = input(
        "¿Quieres activar el soporte de notas de voz? (s/N): "
    ).strip().lower()
    activar = respuesta in ("s", "si", "sí")
    if activar:
        print()
        print("Nota: para que funcione necesitas tener ffmpeg instalado en el sistema")
        print("y las dependencias de requirements-voice.txt instaladas.")
        print("(Si usas install.sh y respondes que si ahi, el instalador ya se encarga de esto.)")
    return activar


def pedir_access_mode():
    print()
    print("Paso 6 de 6: Modo de acceso")
    separador()
    print("  1) Privado (recomendado): solo el admin puede usar el bot")
    print("  2) Abierto: cualquier persona puede usar el bot")
    print()
    respuesta = input("Elige una opcion, ENTER para privado [1]: ").strip()
    return "open" if respuesta == "2" else "private"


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


def main():
    print("=" * 50)
    print("  Configuracion de Memento")
    print("=" * 50)
    print("Este asistente crea el archivo .env que necesita el bot para arrancar.")

    confirmar_sobrescritura()

    token = pedir_token()
    admin_id = pedir_admin_id()
    tz = pedir_timezone()
    bot_name = pedir_bot_name()
    enable_voice = pedir_enable_voice()
    access_mode = pedir_access_mode()

    valores = {
        "TELEGRAM_BOT_TOKEN": token,
        "ADMIN_USER_ID": admin_id,
        "BOT_NAME": bot_name,
        "TIMEZONE": tz,
        "ACCESS_MODE": access_mode,
        "ENABLE_VOICE": "true" if enable_voice else "false",
    }

    escribir_env(valores)

    print()
    print("=" * 50)
    print("Listo! Se creo el archivo .env con esta configuracion:")
    separador()
    print(f"  TELEGRAM_BOT_TOKEN: {enmascarar_token(token)}")
    print(f"  ADMIN_USER_ID:      {admin_id}")
    print(f"  BOT_NAME:           {bot_name}")
    print(f"  TIMEZONE:           {tz}")
    print(f"  ACCESS_MODE:        {access_mode}")
    print(f"  ENABLE_VOICE:       {'true' if enable_voice else 'false'}")
    separador()
    print()
    print("Proximos pasos:")
    print("  - En un servidor con systemd: ./install.sh")
    print("  - O directamente:             python main.py")
    print()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print()
        print("Configuracion cancelada.")
        sys.exit(1)
