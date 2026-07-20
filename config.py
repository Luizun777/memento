#!/usr/bin/env python3
"""
config.py - Configuración de Memento a partir de variables de entorno (.env)

Contrato de variables de entorno:
    TELEGRAM_BOT_TOKEN   (requerida) - token de @BotFather
    ADMIN_USER_ID        (requerida) - ID numérico de Telegram del dueño/admin
    BOT_NAME             (opcional, default "Memento")
    TIMEZONE             (requerida) - zona horaria IANA, ej. America/Mexico_City
    ACCESS_MODE          (opcional, default "private") - "private" u "open"
    ENABLE_VOICE         (opcional, default "false") - "true" o "false"
    DATA_FILE            (opcional, default "data.json")
"""

import os
import sys
import zoneinfo

from dotenv import load_dotenv

load_dotenv()

# ==================== CARGA Y VALIDACIÓN ====================

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
ADMIN_USER_ID = os.getenv("ADMIN_USER_ID")
BOT_NAME = os.getenv("BOT_NAME", "Memento")
TIMEZONE_NAME = os.getenv("TIMEZONE")
ACCESS_MODE = os.getenv("ACCESS_MODE", "private")
ENABLE_VOICE = os.getenv("ENABLE_VOICE", "false").strip().lower() == "true"
DATA_FILE = os.getenv("DATA_FILE", "data.json")

if not BOT_TOKEN:
    print(
        "❌ Falta configuración: no se encontró TELEGRAM_BOT_TOKEN.\n"
        "   Corre 'python setup.py' para configurar el bot antes de iniciarlo."
    )
    sys.exit(1)

if not ADMIN_USER_ID:
    print(
        "❌ Falta configuración: no se encontró ADMIN_USER_ID.\n"
        "   Corre 'python setup.py' para configurar el bot antes de iniciarlo."
    )
    sys.exit(1)

if not TIMEZONE_NAME:
    print(
        "❌ Falta configuración: no se encontró TIMEZONE.\n"
        "   Corre 'python setup.py' para configurar el bot antes de iniciarlo."
    )
    sys.exit(1)

try:
    TZ = zoneinfo.ZoneInfo(TIMEZONE_NAME)
except zoneinfo.ZoneInfoNotFoundError:
    print(
        f"❌ Configuración inválida: TIMEZONE='{TIMEZONE_NAME}' no es una zona horaria "
        "IANA reconocida (ej. America/Mexico_City).\n"
        "   Corre 'python setup.py' para corregir la configuración."
    )
    sys.exit(1)

# ==================== HELPERS DE ACCESO ====================

def is_admin(user_id) -> bool:
    """True si user_id corresponde al administrador configurado."""
    return str(user_id) == ADMIN_USER_ID

def is_allowed(user_id, data) -> bool:
    """True si user_id puede usar el bot, según ACCESS_MODE y la lista de permitidos."""
    if ACCESS_MODE == "open":
        return True
    if is_admin(user_id):
        return True
    allowed_users = data.get("config", {}).get("allowed_users", [])
    return str(user_id) in allowed_users
