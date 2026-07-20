#!/usr/bin/env python3
"""
Bot de Telegram Memento - Plantilla pública y auto-instalable para gestionar
recordatorios, lista de compras, tareas (TODOs) y notas.
Cada instalación se configura mediante variables de entorno (ver config.py y .env.example).
Versión 22.7 de python-telegram-bot
"""

import json
import os
import logging
import re
import subprocess
from datetime import datetime, date, time as dtime
from difflib import SequenceMatcher
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters

from config import BOT_TOKEN, BOT_NAME, TZ, DATA_FILE, ENABLE_VOICE, ACCESS_MODE, is_admin, is_allowed

# Logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Prefijos aceptados para notas rápidas (el más específico primero: 🗒️ antes que 🗒)
NOTE_PREFIXES = ("📋", "📝", "🗒️", "🗒")

# Formatos aceptados para recordatorios
RE_HORA = re.compile(r'^([01]?\d|2[0-3]):([0-5]\d)$')
RE_FECHA_HORA = re.compile(r'^(\d{1,2})/(\d{1,2})(?:/(\d{4}))?\s+([01]?\d|2[0-3]):([0-5]\d)$')

RECORDATORIO_AYUDA = (
    "• `14:30` → todos los días a esa hora\n"
    "• `25/12 14:30` → una sola vez este año\n"
    "• `25/12/2026 14:30` → una sola vez, con año"
)

# ==================== HELPERS ====================

def esc_md(texto):
    """Escapa caracteres especiales de Markdown clásico (parse_mode='Markdown')."""
    texto = str(texto)
    for ch in ("_", "*", "`", "["):
        texto = texto.replace(ch, "\\" + ch)
    return texto

def nuevo_id():
    """ID único basado en el timestamp actual (ms)."""
    return str(int(datetime.now(TZ).timestamp() * 1000))

def parse_cuando(texto):
    """Interpreta la fecha/hora de un recordatorio.

    Devuelve {"hora": "HH:MM", "fecha": None} para diario,
    {"hora": "HH:MM", "fecha": "YYYY-MM-DD"} para una sola vez,
    o None si el formato es inválido o la fecha ya pasó.
    """
    texto = texto.strip()

    m = RE_HORA.match(texto)
    if m:
        hh, mm = int(m.group(1)), int(m.group(2))
        return {"hora": f"{hh:02d}:{mm:02d}", "fecha": None}

    m = RE_FECHA_HORA.match(texto)
    if m:
        dd, mo, yyyy, hh, mm = m.groups()
        dd, mo, hh, mm = int(dd), int(mo), int(hh), int(mm)
        now = datetime.now(TZ)
        year = int(yyyy) if yyyy else now.year
        try:
            fecha = date(year, mo, dd)
        except ValueError:
            return None
        dt = datetime.combine(fecha, dtime(hh, mm), tzinfo=TZ)
        if dt <= now:
            if yyyy:
                return None  # fecha explícita ya pasada
            fecha = date(year + 1, mo, dd)  # sin año -> próxima ocurrencia
        return {"hora": f"{hh:02d}:{mm:02d}", "fecha": fecha.isoformat()}

    return None

def formato_cuando(rec):
    """Texto legible para mostrar la fecha/hora de un recordatorio."""
    if rec.get("fecha"):
        return f"{rec['fecha']} {rec['hora']}"
    return f"🔁 {rec['hora']} diario"

# ==================== DATOS ====================

def migrar_recordatorios(data):
    """Convierte recordatorios del formato viejo (titulo -> 'HH:MM') al nuevo
    (rid -> {titulo, hora, fecha, chat_id}). Mueve entradas 🗒️ a notas y
    descarta basura. Es idempotente: solo actúa sobre entradas viejas (valor str)."""
    cambiado = False
    reminders = data.get("reminders", {})
    notes = data.setdefault("notes", {})

    for user_id, items in list(reminders.items()):
        nuevos = {}
        for titulo, valor in list(items.items()):
            if isinstance(valor, dict):
                nuevos[titulo] = valor  # ya está en formato nuevo
                continue

            cambiado = True
            hora_str = str(valor).strip()

            # Notas mal guardadas como recordatorio (empiezan con 🗒️/🗒)
            es_nota = False
            for p in ("🗒️", "🗒"):
                if titulo.startswith(p):
                    contenido = titulo[len(p):].strip()
                    notes.setdefault(user_id, {})
                    nota_id = f"{nuevo_id()}_{len(notes[user_id])}"
                    notes[user_id][nota_id] = contenido
                    logger.info(f"Migración: movido a notas -> {contenido!r}")
                    es_nota = True
                    break
            if es_nota:
                continue

            # Recordatorio válido -> formato nuevo, diario
            # Artefactos de comandos mal capturados (ej. "/menú", "\help") -> basura
            es_basura = titulo.startswith("/") or titulo.startswith("\\")

            if not es_basura and RE_HORA.match(hora_str):
                hh, mm = hora_str.split(":")
                rid = f"{nuevo_id()}_{len(nuevos)}"
                nuevos[rid] = {
                    "titulo": titulo,
                    "hora": f"{int(hh):02d}:{int(mm):02d}",
                    "fecha": None,
                    "chat_id": int(user_id),
                }
                logger.info(f"Migración: recordatorio diario -> {titulo!r} a las {hora_str}")
            else:
                logger.info(f"Migración: descartado {titulo!r} = {hora_str!r} ({'comando basura' if es_basura else 'no es una hora válida'})")

        reminders[user_id] = nuevos

    if cambiado:
        save_data(data)
    return data

def load_data():
    """Carga datos desde JSON"""
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = {
            "shopping_list": {},
            "reminders": {},
            "todos": {},
            "notes": {},
            "config": {},
        }
    data.setdefault("shopping_list", {})
    data.setdefault("reminders", {})
    data.setdefault("todos", {})
    data.setdefault("notes", {})
    data.setdefault("config", {})
    data["config"].setdefault("allowed_users", [])
    return migrar_recordatorios(data)

def save_data(data):
    """Guarda datos en JSON"""
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False, default=str)

# ==================== PROGRAMACIÓN DE RECORDATORIOS ====================

def _job_name(user_id, rid):
    return f"rec_{user_id}_{rid}"

def cancelar_job_recordatorio(job_queue, user_id, rid):
    if job_queue is None:
        return
    for job in job_queue.get_jobs_by_name(_job_name(user_id, rid)):
        job.schedule_removal()

def programar_recordatorio(job_queue, user_id, rid, rec):
    """Programa el job de un recordatorio. Devuelve False si ya pasó (y no es diario)."""
    hh, mm = map(int, rec["hora"].split(":"))
    job_data = {
        "user_id": user_id,
        "rid": rid,
        "titulo": rec["titulo"],
        "chat_id": rec["chat_id"],
    }

    if not rec.get("fecha"):
        job_data["repetir"] = True
        job_queue.run_daily(
            enviar_recordatorio,
            time=dtime(hh, mm, tzinfo=TZ),
            data=job_data,
            name=_job_name(user_id, rid),
        )
        return True

    dt = datetime.combine(date.fromisoformat(rec["fecha"]), dtime(hh, mm), tzinfo=TZ)
    job_data["repetir"] = False
    if dt <= datetime.now(TZ):
        return False

    job_queue.run_once(
        enviar_recordatorio,
        when=dt,
        data=job_data,
        name=_job_name(user_id, rid),
    )
    return True

async def enviar_recordatorio(context: ContextTypes.DEFAULT_TYPE):
    """Callback que dispara el job_queue: envía el mensaje y limpia si es de una sola vez."""
    job = context.job
    try:
        await context.bot.send_message(
            chat_id=job.data["chat_id"],
            text=f"🔔 *Recordatorio:* {esc_md(job.data['titulo'])}",
            parse_mode="Markdown",
        )
    except Exception as e:
        logger.error(f"Error enviando recordatorio: {e}")

    if not job.data.get("repetir"):
        data = load_data()
        data.get("reminders", {}).get(job.data["user_id"], {}).pop(job.data["rid"], None)
        save_data(data)

async def reprogramar_recordatorios(app: Application):
    """Al iniciar el bot: reprograma los pendientes y avisa los que vencieron mientras estaba apagado."""
    data = load_data()
    for user_id, items in data.get("reminders", {}).items():
        for rid, rec in list(items.items()):
            if not isinstance(rec, dict):
                continue
            ok = programar_recordatorio(app.job_queue, user_id, rid, rec)
            if not ok:
                try:
                    await app.bot.send_message(
                        chat_id=rec["chat_id"],
                        text=f"🔔 *Recordatorio (atrasado):* {esc_md(rec['titulo'])}",
                        parse_mode="Markdown",
                    )
                except Exception as e:
                    logger.error(f"Error avisando recordatorio atrasado: {e}")
                items.pop(rid, None)
    save_data(data)
    logger.info("Recordatorios reprogramados tras iniciar el bot.")

async def guardar_y_programar_recordatorio(update: Update, context: ContextTypes.DEFAULT_TYPE, user_id: str, titulo: str, cuando: dict):
    data = load_data()
    data.setdefault("reminders", {}).setdefault(user_id, {})
    rid = nuevo_id()
    rec = {
        "titulo": titulo,
        "hora": cuando["hora"],
        "fecha": cuando["fecha"],
        "chat_id": update.effective_chat.id,
    }
    data["reminders"][user_id][rid] = rec
    save_data(data)
    programar_recordatorio(context.job_queue, user_id, rid, rec)

    cuando_str = f"el *{rec['fecha']}* a las *{rec['hora']}*" if rec["fecha"] else f"todos los días a las *{rec['hora']}*"
    await update.message.reply_text(
        f"⏰ Recordatorio *{esc_md(titulo)}* programado para {cuando_str}",
        parse_mode="Markdown",
    )

# ==================== MENÚ PRINCIPAL ====================

def _menu_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🛒 Lista de Compras", callback_data="lista_menu")],
        [InlineKeyboardButton("⏰ Recordatorios", callback_data="recordatorios_menu")],
        [InlineKeyboardButton("✅ TODOs", callback_data="todos_menu")],
        [InlineKeyboardButton("📋 Notas", callback_data="notas_menu")],
        [InlineKeyboardButton("❓ Ayuda", callback_data="ayuda")]
    ])

async def mostrar_menu_principal(update: Update, context: ContextTypes.DEFAULT_TYPE, texto=None):
    """Muestra el menú principal, tanto si venimos de un mensaje como de un botón."""
    texto = texto or (
        f"👋 ¡Bienvenido a {BOT_NAME}!\n\n"
        "Gestiona tus recordatorios, lista de compras y tareas.\n\n"
        "Usa /help para ver todos los comandos disponibles."
    )
    keyboard = _menu_keyboard()
    if update.callback_query:
        await update.callback_query.edit_message_text(texto, reply_markup=keyboard)
    else:
        await update.message.reply_text(texto, reply_markup=keyboard)

# ==================== ACCESO ====================

def _texto_acceso_denegado(user_id) -> str:
    """Texto mostrado a usuarios no autorizados cuando el bot está en modo privado."""
    return (
        f"🔒 Este es un bot privado. Tu ID de Telegram es {user_id}. "
        f"Pídele al administrador que te agregue con /allow {user_id}."
    )

# ==================== COMANDOS PRINCIPALES ====================

async def show_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Muestra el menú principal con las notas guardadas"""
    user_id = str(update.effective_user.id)
    data = load_data()
    notas = data.get("notes", {}).get(user_id, {})

    if notas:
        notas_lines = "\n".join(f"  • {esc_md(texto)}" for texto in notas.values())
        notas_section = f"\n\n📋 *Notas guardadas:*\n{notas_lines}"
    else:
        notas_section = "\n\n📋 *Notas:* vacías"

    await update.message.reply_text(
        "📋 *Menú Principal*\n\n"
        "🛒 Lista de Compras\n"
        "⏰ Recordatorios\n"
        "✅ TODOs\n"
        "📋 Notas"
        + notas_section,
        reply_markup=_menu_keyboard(),
        parse_mode="Markdown"
    )

async def show_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Muestra la ayuda con los comandos disponibles"""
    voice_section = ""
    if ENABLE_VOICE:
        voice_section = (
            "\n🎤 **Notas de voz**\n"
            f"   • Envía un audio y {BOT_NAME} intenta transcribirlo y ejecutar el comando\n"
            "   • Funciona con lista de compras, recordatorios y TODOs\n"
        )

    help_text = f"""
📚 **COMANDOS DISPONIBLES DE {BOT_NAME}**

**/start** - Inicia el bot
**/menu** - Muestra el menú principal
**/help** - Muestra esta ayuda
**/id** - Muestra tu ID de Telegram

---

📋 **FUNCIONES PRINCIPALES**

🛒 **Lista de Compras**
   • Agrega items que necesitas comprar
   • Marca items como comprados o bórralos uno por uno
   • Limpia la lista completa (con confirmación)

⏰ **Recordatorios**
   • `14:30` → todos los días a esa hora
   • `25/12 14:30` o `25/12/2026 14:30` → una sola vez
   • Te llegará un mensaje automático a esa fecha y hora
   • Edítalos o bórralos cuando quieras

✅ **TODOs (Tareas)**
   • Crea listas de tareas
   • Marca tareas como completadas
   • Organiza tu trabajo

📋 **Notas**
   • Escribe 📋 tu nota (también funciona con 📝 o 🗒️)
   • 📋 solo → ver tus notas
   • Edítalas o bórralas desde el menú
{voice_section}
---

💡 **CONSEJOS**

• Usa /menu para volver al menú en cualquier momento
• Tus datos se guardan automáticamente

---

¿Necesitas ayuda con algo específico? Usa /menu para empezar.
"""
    await update.message.reply_text(help_text, parse_mode="Markdown")

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Comando /start - Menú principal"""
    user_id = str(update.effective_user.id)
    data = load_data()

    if not is_allowed(update.effective_user.id, data):
        await update.message.reply_text(_texto_acceso_denegado(update.effective_user.id))
        return

    user_name = update.effective_user.first_name or "Usuario"

    if "users" not in data:
        data["users"] = {}

    existente = data["users"].get(user_id, {})
    data["users"][user_id] = {
        "nombre": user_name,
        "username": update.effective_user.username,
        "first_seen": existente.get("first_seen", datetime.now(TZ).isoformat()),
    }
    save_data(data)

    await mostrar_menu_principal(update, context)

async def cmd_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Comando /id - siempre disponible, sin control de acceso: muestra el ID de Telegram del usuario"""
    await update.message.reply_text(f"Tu ID de Telegram es: {update.effective_user.id}")

# ==================== ADMINISTRACIÓN (solo admin) ====================

async def cmd_config(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Comando /config - solo admin: muestra los ajustes actuales del bot"""
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("Este comando es solo para el administrador.")
        return

    data = load_data()
    allowed_users = data.get("config", {}).get("allowed_users", [])
    allowed_str = ", ".join(allowed_users) if allowed_users else "(ninguno)"

    texto = (
        "⚙️ *Configuración actual*\n\n"
        f"• BOT\\_NAME: `{esc_md(BOT_NAME)}`\n"
        f"• TIMEZONE: `{esc_md(str(TZ))}`\n"
        f"• ACCESS\\_MODE: `{esc_md(ACCESS_MODE)}`\n"
        f"• ENABLE\\_VOICE: `{ENABLE_VOICE}`\n\n"
        f"👥 *Usuarios permitidos:* {esc_md(allowed_str)}\n\n"
        "BOT\\_NAME, TIMEZONE, ACCESS\\_MODE y ENABLE\\_VOICE se cambian editando el "
        "archivo `.env` y reiniciando el servicio.\n"
        "La lista de usuarios permitidos se administra con /allow y /deny, sin reiniciar."
    )
    await update.message.reply_text(texto, parse_mode="Markdown")

async def cmd_allow(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Comando /allow <user_id> - solo admin: agrega un usuario a la lista de permitidos"""
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("Este comando es solo para el administrador.")
        return

    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("Uso correcto: /allow 123456")
        return

    nuevo_user_id = context.args[0]
    data = load_data()
    allowed_users = data.setdefault("config", {}).setdefault("allowed_users", [])
    if nuevo_user_id not in allowed_users:
        allowed_users.append(nuevo_user_id)
        save_data(data)
        await update.message.reply_text(f"✅ Usuario {nuevo_user_id} agregado a la lista de permitidos.")
    else:
        await update.message.reply_text(f"El usuario {nuevo_user_id} ya estaba permitido.")

async def cmd_deny(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Comando /deny <user_id> - solo admin: quita un usuario de la lista de permitidos"""
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("Este comando es solo para el administrador.")
        return

    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("Uso correcto: /deny 123456")
        return

    user_id_arg = context.args[0]
    data = load_data()
    allowed_users = data.setdefault("config", {}).setdefault("allowed_users", [])
    if user_id_arg in allowed_users:
        allowed_users.remove(user_id_arg)
        save_data(data)
        await update.message.reply_text(f"✅ Usuario {user_id_arg} removido de la lista de permitidos.")
    else:
        await update.message.reply_text(f"El usuario {user_id_arg} no estaba en la lista de permitidos.")

# ==================== LISTA DE COMPRAS ====================

async def lista_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Menú de lista de compras"""
    query = update.callback_query
    await query.answer()

    keyboard = [
        [InlineKeyboardButton("➕ Agregar", callback_data="lista_agregar")],
        [InlineKeyboardButton("👁️ Ver", callback_data="lista_ver")],
        [InlineKeyboardButton("🗑️ Limpiar", callback_data="lista_limpiar")],
        [InlineKeyboardButton("⬅️ Atrás", callback_data="menu_principal")]
    ]
    await query.edit_message_text("🛒 Lista de Compras", reply_markup=InlineKeyboardMarkup(keyboard))

async def lista_ver(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Ver lista de compras, con botones para marcar/borrar cada ítem"""
    query = update.callback_query
    await query.answer()

    user_id = str(update.effective_user.id)
    data = load_data()
    lista = data["shopping_list"].get(user_id, {})

    if not lista:
        texto = "📭 Tu lista está vacía"
        keyboard = [[InlineKeyboardButton("⬅️ Atrás", callback_data="lista_menu")]]
    else:
        texto = "🛒 *Tu Lista de Compras*\n\n"
        keyboard = []
        for idx, (item, completado) in enumerate(lista.items()):
            emoji = "✅" if completado else "⬜"
            texto += f"{emoji} {esc_md(item)}\n"
            keyboard.append([
                InlineKeyboardButton(f"{emoji} {item[:20]}", callback_data=f"lista_toggle:{idx}"),
                InlineKeyboardButton("🗑", callback_data=f"lista_borrar:{idx}"),
            ])
        keyboard.append([InlineKeyboardButton("🗑️ Borrar todo", callback_data="lista_limpiar")])
        keyboard.append([InlineKeyboardButton("⬅️ Atrás", callback_data="lista_menu")])

    await query.edit_message_text(texto, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")

async def lista_agregar(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Solicita items para agregar"""
    query = update.callback_query
    await query.answer()

    await query.edit_message_text(
        "✍️ Escribe los items a agregar (separados por coma):\n"
        "Ej: Leche, Pan, Huevos"
    )
    context.user_data["esperando_lista"] = True

# ==================== RECORDATORIOS ====================

async def recordatorios_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Menú de recordatorios"""
    query = update.callback_query
    await query.answer()

    keyboard = [
        [InlineKeyboardButton("➕ Nuevo", callback_data="recordatorio_nuevo")],
        [InlineKeyboardButton("👁️ Ver todos", callback_data="recordatorio_ver")],
        [InlineKeyboardButton("⬅️ Atrás", callback_data="menu_principal")]
    ]
    await query.edit_message_text("⏰ Recordatorios", reply_markup=InlineKeyboardMarkup(keyboard))

async def recordatorio_nuevo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Crear nuevo recordatorio"""
    query = update.callback_query
    await query.answer()

    await query.edit_message_text(f"⏰ ¿Cuándo?\n\n{RECORDATORIO_AYUDA}", parse_mode="Markdown")
    context.user_data["esperando_hora"] = True

async def recordatorio_ver(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Ver todos los recordatorios, con botones para editar/borrar cada uno"""
    query = update.callback_query
    await query.answer()

    user_id = str(update.effective_user.id)
    data = load_data()
    recordatorios = data.get("reminders", {}).get(user_id, {})

    if not recordatorios:
        texto = "📭 No tienes recordatorios"
        keyboard = [[InlineKeyboardButton("⬅️ Atrás", callback_data="recordatorios_menu")]]
    else:
        texto = "⏰ *Tus Recordatorios*\n\n"
        keyboard = []
        for rid, rec in recordatorios.items():
            texto += f"🔔 {formato_cuando(rec)} — {esc_md(rec['titulo'])}\n"
            keyboard.append([
                InlineKeyboardButton(f"✏️ {rec['titulo'][:20]}", callback_data=f"recordatorio_editar:{rid}"),
                InlineKeyboardButton("🗑", callback_data=f"recordatorio_borrar:{rid}"),
            ])
        keyboard.append([InlineKeyboardButton("⬅️ Atrás", callback_data="recordatorios_menu")])

    await query.edit_message_text(texto, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")

# ==================== TODOs ====================

async def todos_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Menú de TODOs"""
    query = update.callback_query
    await query.answer()

    keyboard = [
        [InlineKeyboardButton("➕ Nuevo TODO", callback_data="todo_nuevo")],
        [InlineKeyboardButton("👁️ Ver todos", callback_data="todo_ver")],
        [InlineKeyboardButton("⬅️ Atrás", callback_data="menu_principal")]
    ]
    await query.edit_message_text("✅ TODOs", reply_markup=InlineKeyboardMarkup(keyboard))

async def todo_nuevo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Crear nuevo TODO"""
    query = update.callback_query
    await query.answer()

    await query.edit_message_text("✍️ Nombre del TODO:")
    context.user_data["esperando_todo"] = True

async def todo_ver(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Ver todos los TODOs"""
    query = update.callback_query
    await query.answer()

    user_id = str(update.effective_user.id)
    data = load_data()
    todos = data["todos"].get(user_id, {})

    if not todos:
        texto = "📭 No tienes TODOs"
    else:
        texto = "✅ **Tus TODOs**\n\n"
        for titulo, info in todos.items():
            completado = "✅" if info.get("completado", False) else "⬜"
            texto += f"{completado} {esc_md(titulo)}\n"

    keyboard = [[InlineKeyboardButton("⬅️ Atrás", callback_data="todos_menu")]]
    await query.edit_message_text(texto, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")

# ==================== NOTAS ====================

async def notas_menu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    keyboard = [
        [InlineKeyboardButton("➕ Nueva nota", callback_data="nota_nueva")],
        [InlineKeyboardButton("👁️ Ver notas", callback_data="notas_ver")],
        [InlineKeyboardButton("⬅️ Atrás", callback_data="menu_principal")]
    ]
    await query.edit_message_text("📋 Notas", reply_markup=InlineKeyboardMarkup(keyboard))

async def nota_nueva(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    await query.edit_message_text("✍️ Escribe tu nota:")
    context.user_data["esperando_nota"] = True

async def notas_ver(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Ver notas, con botones para editar/borrar cada una"""
    query = update.callback_query
    await query.answer()
    user_id = str(update.effective_user.id)
    data = load_data()
    notas = data.get("notes", {}).get(user_id, {})

    if not notas:
        texto = "📭 No tienes notas"
        keyboard = [[InlineKeyboardButton("⬅️ Atrás", callback_data="notas_menu")]]
    else:
        texto = "📋 *Tus Notas:*\n\n"
        keyboard = []
        for nota_id, nota_texto in notas.items():
            texto += f"• {esc_md(nota_texto)}\n"
            keyboard.append([
                InlineKeyboardButton(f"✏️ {nota_texto[:20]}", callback_data=f"nota_editar:{nota_id}"),
                InlineKeyboardButton("🗑", callback_data=f"nota_borrar:{nota_id}"),
            ])
        keyboard.append([InlineKeyboardButton("🗑 Borrar todas", callback_data="notas_limpiar")])
        keyboard.append([InlineKeyboardButton("⬅️ Atrás", callback_data="notas_menu")])

    await query.edit_message_text(texto, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")

async def notas_ver_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Muestra notas como mensaje normal"""
    user_id = str(update.effective_user.id)
    data = load_data()
    notas = data.get("notes", {}).get(user_id, {})
    if not notas:
        await update.message.reply_text("📋 No tienes notas.\nEscribe 📋 tu nota para agregar.")
        return
    lines = ["📋 *Tus Notas:*\n"]
    for nota_texto in notas.values():
        lines.append(f"• {esc_md(nota_texto)}")
    keyboard = [[InlineKeyboardButton("Ver, editar y borrar", callback_data="notas_ver")]]
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))

# ==================== FUNCIONES DE AUDIO ====================

# Diccionario de palabras españolas comunes para búsqueda
SPANISH_WORDS = [
    "agrega", "leche", "pan", "huevo", "mantequilla", "queso", "yogur",
    "manzana", "platano", "zanahoria", "papa", "tomate", "cebolla", "ajo",
    "aceite", "sal", "azucar", "harina", "arroz", "fideos", "cafe", "te",
    "lista", "compras", "recordatorio", "recordar", "guardar", "tarea", "todo",
    "agregado", "eliminado", "eliminada", "borrado", "borrada"
]

# Mapeo de errores comunes en transcripción inglesa
ERROR_CORRECTIONS = {
    "the religion": "leche",
    "one candidate": "agrega",
    "bits": "leche",
    "one of them": "agrega",
    "a compass": "compras",
    "religion": "leche",
    "candidate": "agrega"
}

def fuzzy_match(word, candidates, threshold=0.6):
    """Encuentra la mejor coincidencia para una palabra"""
    best_match = None
    best_ratio = threshold

    for candidate in candidates:
        ratio = SequenceMatcher(None, word, candidate).ratio()
        if ratio > best_ratio:
            best_ratio = ratio
            best_match = candidate

    return best_match

def improve_transcription(text):
    """Mejora la transcripción usando fuzzy matching y correcciones"""
    if not text:
        return text

    text_lower = text.lower()

    # Primero intentar correcciones comunes
    for error, correction in ERROR_CORRECTIONS.items():
        if error in text_lower:
            logger.info(f"Corrigiendo error común: '{error}' → '{correction}'")
            text_lower = text_lower.replace(error, correction)

    # Luego fuzzy matching para palabras españolas
    words = text_lower.split()
    improved_words = []

    for word in words:
        match = fuzzy_match(word, SPANISH_WORDS, threshold=0.65)
        if match:
            logger.info(f"Fuzzy match: '{word}' → '{match}'")
            improved_words.append(match)
        else:
            improved_words.append(word)

    improved = ' '.join(improved_words)
    logger.info(f"Transcripción mejorada: {text_lower} → {improved}")
    return improved

async def transcribe_audio(file_path):
    """Transcribe audio usando PocketSphinx con correcciones"""
    try:
        # Convertir a WAV si es necesario
        wav_path = file_path.replace(file_path.split('.')[-1], 'wav')
        if not file_path.endswith('.wav'):
            logger.info(f"Convirtiendo {file_path} a WAV...")
            result = subprocess.run(
                ['ffmpeg', '-i', file_path, '-ar', '16000', '-ac', '1', wav_path, '-y'],
                capture_output=True,
                timeout=30
            )
            if result.returncode != 0:
                logger.error(f"Error convirtiendo: {result.stderr.decode()}")
                return None
        else:
            wav_path = file_path

        # Usar PocketSphinx para transcribir
        try:
            from pocketsphinx import AudioFile
            logger.info(f"Transcribiendo {wav_path} con PocketSphinx...")

            # Usar AudioFile de PocketSphinx
            for phrase in AudioFile(wav_path):
                segments = phrase.segments(detailed=False)
                if segments:
                    # segments es una lista de segmentos, unir todos
                    text = ' '.join(str(seg) for seg in segments)
                    if text.strip():
                        logger.info(f"Transcripción bruta: {text}")
                        # Mejorar la transcripción
                        improved = improve_transcription(text)
                        return improved.lower().strip()

            # Si no hay resultado
            logger.warning("AudioFile no retornó texto")
            return None

        except Exception as e:
            logger.error(f"Error con AudioFile: {e}")
            # Alternativa: usar línea de comandos
            try:
                logger.info("Intentando con pocketsphinx CLI...")
                result = subprocess.run(
                    ['pocketsphinx', '-infile', wav_path],
                    capture_output=True,
                    text=True,
                    timeout=30
                )
                if result.returncode == 0 and result.stdout:
                    text = result.stdout.lower().strip()
                    logger.info(f"CLI transcripción bruta: {text}")
                    improved = improve_transcription(text)
                    return improved
                else:
                    logger.error(f"CLI error: {result.stderr}")
                    return None
            except Exception as e2:
                logger.error(f"Error con CLI: {e2}")
                return None

    except Exception as e:
        logger.error(f"Error transcribiendo audio: {e}")
        return None

async def process_audio_command(update: Update, context: ContextTypes.DEFAULT_TYPE, transcript: str):
    """Procesa comandos de voz con palabras clave"""
    user_id = str(update.effective_user.id)
    data = load_data()
    transcript_lower = transcript.lower()

    logger.info(f"Procesando comando de voz: {transcript}")

    # LISTA DE COMPRAS - Buscar palabras clave
    if any(word in transcript_lower for word in ["lista", "compra", "agreg", "guard", "leche", "pan", "huevo"]):
        if user_id not in data["shopping_list"]:
            data["shopping_list"][user_id] = {}

        # Palabras clave para identificar items
        common_items = ["leche", "pan", "huevo", "mantequilla", "queso", "yogur", "manzana",
                       "platano", "zanahoria", "papa", "tomate", "cebolla", "ajo", "aceite",
                       "sal", "azucar", "harina", "arroz", "fideos", "cafe", "te"]

        found_items = []
        for item in common_items:
            if item in transcript_lower:
                found_items.append(item)

        # Si encontramos items, agregarlos
        if found_items:
            for item in found_items:
                data["shopping_list"][user_id][item] = False

            save_data(data)
            items_str = ", ".join(found_items)
            await update.message.reply_text(f"✅ Agregado a tu lista: {items_str}")
            logger.info(f"Items agregados: {items_str}")
            return
        else:
            # Si no encontramos items comunes, extraer palabras después de palabras clave
            words = transcript_lower.split()
            for keyword in ["guarda", "agrega", "agreg", "guard"]:
                if keyword in transcript_lower:
                    try:
                        idx = words.index(keyword)
                        items = " ".join(words[idx+1:])
                        # Limpiar
                        items = items.replace("a la lista de compras", "").replace("lista de compras", "").strip()
                        if items and len(items) > 1:
                            data["shopping_list"][user_id][items] = False
                            save_data(data)
                            await update.message.reply_text(f"✅ Agregado a tu lista: {items}")
                            logger.info(f"Item agregado: {items}")
                            return
                    except:
                        pass

    # RECORDATORIOS
    elif any(word in transcript_lower for word in ["recordatorio", "recuerda", "hora", "alarm"]):
        await update.message.reply_text(
            "⏰ Para crear recordatorio:\n"
            "1. Di: 'recordatorio a las 14:30'\n"
            "2. Luego escribe qué recordar"
        )
        return

    # TODOs
    elif any(word in transcript_lower for word in ["todo", "tarea", "hacer"]):
        await update.message.reply_text(
            "✅ Para crear TODO:\n"
            "1. Di el nombre de la tarea\n"
            "2. Ej: 'comprar leche'"
        )
        return

    # Si no reconoce nada
    await update.message.reply_text(
        f"🎤 Escuché: \"{transcript}\"\n\n"
        "Puedo ayudarte con:\n"
        "• 'Agrega [item] a la lista' (ej: leche, pan, huevo)\n"
        "• 'Recordatorio a las [HH:MM]'\n"
        "• 'TODO [nombre de tarea]'"
    )

# ==================== MANEJADORES DE TEXTO ====================

async def _show_lista_text(update: Update, user_id: str):
    """Muestra la lista de compras como mensaje normal (no callback)"""
    data = load_data()
    items = data["shopping_list"].get(user_id, {})
    if not items:
        await update.message.reply_text("🛒 Tu lista está vacía.\nEscribe 🛒 leche pan huevos para agregar.")
        return

    lines = ["🛒 *Tu Lista de Compras:*\n"]
    for item, comprado in items.items():
        icon = "✅" if comprado else "⬜"
        lines.append(f"{icon} {esc_md(item)}")

    keyboard = [[InlineKeyboardButton("Ver y editar (borrar/marcar)", callback_data="lista_ver")]]
    await update.message.reply_text(
        "\n".join(lines),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )

async def handle_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Maneja mensajes de texto"""
    user_id = str(update.effective_user.id)
    data = load_data()

    if not is_allowed(update.effective_user.id, data):
        await update.message.reply_text(_texto_acceso_denegado(update.effective_user.id))
        return

    text = update.message.text.strip()

    # ── EMOJI SHORTCUTS ──────────────────────────────────────────────────

    # 🛒 solo → ver lista
    if text == "🛒":
        await _show_lista_text(update, user_id)
        return

    # 🛒 texto → agregar a lista
    if text.startswith("🛒 ") or text.startswith("🛒\n"):
        contenido = text[len("🛒"):].strip()
        if "," in contenido:
            items = [i.strip() for i in contenido.split(",") if i.strip()]
        else:
            items = [contenido]
        if items:
            if user_id not in data["shopping_list"]:
                data["shopping_list"][user_id] = {}
            for item in items:
                data["shopping_list"][user_id][item] = False
            save_data(data)
            lista = ", ".join(esc_md(i) for i in items)
            await update.message.reply_text(f"🛒 Agregado a tu lista: *{lista}*", parse_mode="Markdown")
        return

    # ✅ solo → ver TODOs
    if text == "✅":
        await todo_ver_text(update, context)
        return

    # ✅ texto → agregar TODO
    if text.startswith("✅ ") or text.startswith("✅\n"):
        contenido = text[len("✅"):].strip()
        if contenido:
            if user_id not in data["todos"]:
                data["todos"][user_id] = {}
            data["todos"][user_id][contenido] = {"completado": False, "subtareas": []}
            save_data(data)
            await update.message.reply_text(f"✅ Tarea guardada: *{esc_md(contenido)}*", parse_mode="Markdown")
        return

    # 📋/📝/🗒️ solo → ver notas
    if text in NOTE_PREFIXES:
        await notas_ver_text(update, context)
        return

    # 📋/📝/🗒️ texto → agregar nota (con o sin ":")
    for prefijo in NOTE_PREFIXES:
        if text.startswith(prefijo) and len(text) > len(prefijo):
            contenido = text[len(prefijo):].strip().lstrip(":").strip()
            if contenido:
                data.setdefault("notes", {}).setdefault(user_id, {})
                nota_id = nuevo_id()
                data["notes"][user_id][nota_id] = contenido
                save_data(data)
                await update.message.reply_text(f"📋 Nota guardada: *{esc_md(contenido)}*", parse_mode="Markdown")
            return

    # ⏰ solo → ver recordatorios
    if text == "⏰":
        await recordatorio_ver_text(update, context)
        return

    # ⏰ texto → agregar recordatorio (pide fecha/hora)
    if text.startswith("⏰ ") or text.startswith("⏰\n"):
        contenido = text[len("⏰"):].strip()
        if contenido:
            context.user_data["esperando_hora_para"] = contenido
            await update.message.reply_text(
                f"⏰ ¿Cuándo? (recordatorio: *{esc_md(contenido)}*)\n\n{RECORDATORIO_AYUDA}",
                parse_mode="Markdown"
            )
        return

    # ── ESTADOS DE CONVERSACIÓN ──────────────────────────────────────────

    if context.user_data.get("editando_nota"):
        nota_id = context.user_data.pop("editando_nota")
        data.setdefault("notes", {}).setdefault(user_id, {})
        if nota_id in data["notes"][user_id]:
            data["notes"][user_id][nota_id] = text
            save_data(data)
            await update.message.reply_text(f"✏️ Nota actualizada: *{esc_md(text)}*", parse_mode="Markdown")
        else:
            await update.message.reply_text("❌ Esa nota ya no existe.")
        return

    if context.user_data.get("editando_recordatorio"):
        rid = context.user_data["editando_recordatorio"]
        cuando = parse_cuando(text)
        if not cuando:
            await update.message.reply_text(f"❌ Formato inválido.\n\n{RECORDATORIO_AYUDA}", parse_mode="Markdown")
            return
        context.user_data.pop("editando_recordatorio")
        rec = data.get("reminders", {}).get(user_id, {}).get(rid)
        if rec:
            cancelar_job_recordatorio(context.job_queue, user_id, rid)
            rec["hora"] = cuando["hora"]
            rec["fecha"] = cuando["fecha"]
            save_data(data)
            programar_recordatorio(context.job_queue, user_id, rid, rec)
            await update.message.reply_text(f"✅ Recordatorio *{esc_md(rec['titulo'])}* actualizado.", parse_mode="Markdown")
        else:
            await update.message.reply_text("❌ Ese recordatorio ya no existe.")
        return

    if context.user_data.get("esperando_nota"):
        data.setdefault("notes", {}).setdefault(user_id, {})
        nota_id = nuevo_id()
        data["notes"][user_id][nota_id] = text
        save_data(data)
        context.user_data["esperando_nota"] = False
        await update.message.reply_text(f"📋 Nota guardada: *{esc_md(text)}*", parse_mode="Markdown")
        return

    if context.user_data.get("esperando_hora_para"):
        titulo = context.user_data["esperando_hora_para"]
        cuando = parse_cuando(text)
        if not cuando:
            await update.message.reply_text(f"❌ No entendí la fecha/hora.\n\n{RECORDATORIO_AYUDA}", parse_mode="Markdown")
            return
        context.user_data.pop("esperando_hora_para")
        await guardar_y_programar_recordatorio(update, context, user_id, titulo, cuando)
        return

    if context.user_data.get("esperando_lista"):
        items = [item.strip() for item in text.split(",")]
        if user_id not in data["shopping_list"]:
            data["shopping_list"][user_id] = {}
        for item in items:
            data["shopping_list"][user_id][item] = False
        save_data(data)
        context.user_data["esperando_lista"] = False
        await update.message.reply_text(f"✅ Agregados {len(items)} items a tu lista")
        return

    if context.user_data.get("esperando_hora"):
        cuando = parse_cuando(text)
        if not cuando:
            await update.message.reply_text(f"❌ Formato inválido.\n\n{RECORDATORIO_AYUDA}", parse_mode="Markdown")
            return
        context.user_data["recordatorio_cuando"] = cuando
        context.user_data["esperando_hora"] = False
        context.user_data["esperando_recordatorio_titulo"] = True
        await update.message.reply_text("¿Cuál es el recordatorio?")
        return

    if context.user_data.get("esperando_recordatorio_titulo"):
        cuando = context.user_data.pop("recordatorio_cuando", None)
        context.user_data["esperando_recordatorio_titulo"] = False
        if cuando:
            await guardar_y_programar_recordatorio(update, context, user_id, text, cuando)
        return

    if context.user_data.get("esperando_todo"):
        if user_id not in data["todos"]:
            data["todos"][user_id] = {}
        data["todos"][user_id][text] = {"completado": False, "subtareas": []}
        save_data(data)
        await update.message.reply_text(f"✅ TODO '{esc_md(text)}' creado", parse_mode="Markdown")
        context.user_data["esperando_todo"] = False
        return

    # ── TEXTO LIBRE → preguntar dónde guardar ────────────────────────────
    context.user_data["pending_text"] = text
    keyboard = [
        [
            InlineKeyboardButton("🛒 Lista de Compras", callback_data="guardar_lista"),
            InlineKeyboardButton("✅ TODO", callback_data="guardar_todo"),
        ],
        [
            InlineKeyboardButton("⏰ Recordatorio", callback_data="guardar_recordatorio"),
            InlineKeyboardButton("📋 Nota", callback_data="guardar_nota"),
        ],
        [InlineKeyboardButton("❌ Cancelar", callback_data="guardar_cancelar")],
    ]
    await update.message.reply_text(
        f"📝 *\"{esc_md(text)}\"*\n\n¿Dónde quieres guardarlo?",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def todo_ver_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Muestra TODOs como mensaje normal"""
    user_id = str(update.effective_user.id)
    data = load_data()
    todos = data["todos"].get(user_id, {})
    if not todos:
        await update.message.reply_text("✅ No tienes tareas.\nEscribe ✅ lavar ropa para agregar.")
        return
    lines = ["✅ *Tus TODOs:*\n"]
    for titulo, info in todos.items():
        icon = "✅" if info.get("completado") else "⬜"
        lines.append(f"{icon} {esc_md(titulo)}")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")


async def recordatorio_ver_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Muestra recordatorios como mensaje normal"""
    user_id = str(update.effective_user.id)
    data = load_data()
    reminders = data.get("reminders", {}).get(user_id, {})
    if not reminders:
        await update.message.reply_text("⏰ No tienes recordatorios.\nEscribe ⏰ llamar al doctor para agregar.")
        return
    lines = ["⏰ *Tus Recordatorios:*\n"]
    for rec in reminders.values():
        lines.append(f"• {esc_md(rec['titulo'])} — {formato_cuando(rec)}")
    keyboard = [[InlineKeyboardButton("Ver, editar y borrar", callback_data="recordatorio_ver")]]
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))

# ==================== CALLBACK HANDLERS ====================

async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Maneja clics en botones"""
    query = update.callback_query
    await query.answer()
    user_id = str(update.effective_user.id)

    if not is_allowed(update.effective_user.id, load_data()):
        await query.edit_message_text(_texto_acceso_denegado(update.effective_user.id))
        return

    if query.data == "menu_principal":
        await mostrar_menu_principal(update, context)
    elif query.data == "lista_menu":
        await lista_menu(update, context)
    elif query.data == "lista_agregar":
        await lista_agregar(update, context)
    elif query.data == "lista_ver":
        await lista_ver(update, context)

    elif query.data.startswith("lista_toggle:"):
        idx = int(query.data.split(":", 1)[1])
        data = load_data()
        lista = data["shopping_list"].get(user_id, {})
        keys = list(lista.keys())
        if idx < len(keys):
            item = keys[idx]
            lista[item] = not lista[item]
            save_data(data)
        await lista_ver(update, context)

    elif query.data.startswith("lista_borrar:"):
        idx = int(query.data.split(":", 1)[1])
        data = load_data()
        lista = data["shopping_list"].get(user_id, {})
        keys = list(lista.keys())
        if idx < len(keys):
            item = keys[idx]
            del lista[item]
            save_data(data)
            await query.answer(f"Borrado: {item[:30]}")
        await lista_ver(update, context)

    elif query.data == "lista_limpiar":
        lista = load_data()["shopping_list"].get(user_id, {})
        if not lista:
            await query.edit_message_text("📭 Tu lista ya está vacía.")
        else:
            keyboard = [[
                InlineKeyboardButton("✅ Sí, borrar todo", callback_data="lista_limpiar_si"),
                InlineKeyboardButton("❌ No", callback_data="lista_ver"),
            ]]
            await query.edit_message_text("¿Borrar TODA la lista de compras?", reply_markup=InlineKeyboardMarkup(keyboard))

    elif query.data == "lista_limpiar_si":
        data = load_data()
        data["shopping_list"][user_id] = {}
        save_data(data)
        await query.edit_message_text("✅ Lista limpiada")

    elif query.data == "recordatorios_menu":
        await recordatorios_menu(update, context)
    elif query.data == "recordatorio_nuevo":
        await recordatorio_nuevo(update, context)
    elif query.data == "recordatorio_ver":
        await recordatorio_ver(update, context)

    elif query.data.startswith("recordatorio_borrar:"):
        rid = query.data.split(":", 1)[1]
        data = load_data()
        recs = data.get("reminders", {}).get(user_id, {})
        rec = recs.pop(rid, None)
        save_data(data)
        if rec:
            cancelar_job_recordatorio(context.job_queue, user_id, rid)
            await query.answer(f"Borrado: {rec['titulo'][:30]}")
        await recordatorio_ver(update, context)

    elif query.data.startswith("recordatorio_editar:"):
        rid = query.data.split(":", 1)[1]
        data = load_data()
        rec = data.get("reminders", {}).get(user_id, {}).get(rid)
        if rec:
            context.user_data["editando_recordatorio"] = rid
            await query.edit_message_text(
                f"✏️ Editando *{esc_md(rec['titulo'])}*\n\nEscribe la nueva fecha/hora:\n\n{RECORDATORIO_AYUDA}",
                parse_mode="Markdown"
            )
        else:
            await query.edit_message_text("❌ Ese recordatorio ya no existe.")

    elif query.data == "todos_menu":
        await todos_menu(update, context)
    elif query.data == "todo_nuevo":
        await todo_nuevo(update, context)
    elif query.data == "todo_ver":
        await todo_ver(update, context)

    elif query.data == "notas_menu":
        await notas_menu(update, context)
    elif query.data == "nota_nueva":
        await nota_nueva(update, context)
    elif query.data == "notas_ver":
        await notas_ver(update, context)
    elif query.data == "notas_limpiar":
        data = load_data()
        data.setdefault("notes", {})[user_id] = {}
        save_data(data)
        await query.edit_message_text("🗑 Todas las notas borradas.")
    elif query.data.startswith("nota_borrar:"):
        nota_id = query.data.split(":", 1)[1]
        data = load_data()
        notas = data.get("notes", {}).get(user_id, {})
        nota_texto = notas.pop(nota_id, None)
        save_data(data)
        if nota_texto:
            await query.answer(f"Borrada: {nota_texto[:30]}")
        await notas_ver(update, context)
    elif query.data.startswith("nota_editar:"):
        nota_id = query.data.split(":", 1)[1]
        data = load_data()
        nota_texto = data.get("notes", {}).get(user_id, {}).get(nota_id)
        if nota_texto is not None:
            context.user_data["editando_nota"] = nota_id
            await query.edit_message_text(
                f"✏️ Editando nota:\n_{esc_md(nota_texto)}_\n\nEscribe el nuevo texto:",
                parse_mode="Markdown"
            )
        else:
            await query.edit_message_text("❌ Esa nota ya no existe.")

    elif query.data == "ayuda":
        await query.edit_message_text(
            "📚 **Guía de Uso**\n\n"
            "🛒 **Lista de Compras** — marca o borra ítems uno por uno\n"
            "⏰ **Recordatorios** — con fecha y hora, te llegan solos\n"
            "✅ **TODOs**\n"
            "📋 **Notas** — escribe 📋 tu nota\n\n"
            "Usa los botones para navegar.",
            parse_mode="Markdown"
        )

    # ── Guardar texto libre ──────────────────────────────────────────────
    elif query.data == "guardar_lista":
        text = context.user_data.pop("pending_text", None)
        if text:
            data = load_data()
            if "," in text:
                items = [i.strip() for i in text.split(",") if i.strip()]
            else:
                items = [text]
            if user_id not in data["shopping_list"]:
                data["shopping_list"][user_id] = {}
            for item in items:
                data["shopping_list"][user_id][item] = False
            save_data(data)
            await query.edit_message_text(f"🛒 Guardado en lista de compras: *{esc_md(text)}*", parse_mode="Markdown")

    elif query.data == "guardar_todo":
        text = context.user_data.pop("pending_text", None)
        if text:
            data = load_data()
            if user_id not in data["todos"]:
                data["todos"][user_id] = {}
            data["todos"][user_id][text] = {"completado": False, "subtareas": []}
            save_data(data)
            await query.edit_message_text(f"✅ Guardado como TODO: *{esc_md(text)}*", parse_mode="Markdown")

    elif query.data == "guardar_nota":
        text = context.user_data.pop("pending_text", None)
        if text:
            data = load_data()
            data.setdefault("notes", {}).setdefault(user_id, {})
            nota_id = nuevo_id()
            data["notes"][user_id][nota_id] = text
            save_data(data)
            await query.edit_message_text(f"📋 Guardado como nota: *{esc_md(text)}*", parse_mode="Markdown")

    elif query.data == "guardar_recordatorio":
        text = context.user_data.get("pending_text")
        if text:
            context.user_data["esperando_hora_para"] = context.user_data.pop("pending_text")
            await query.edit_message_text(
                f"⏰ ¿Cuándo quieres el recordatorio?\n*{esc_md(text)}*\n\n{RECORDATORIO_AYUDA}",
                parse_mode="Markdown"
            )

    elif query.data == "guardar_cancelar":
        context.user_data.pop("pending_text", None)
        await query.edit_message_text("❌ Cancelado.")

# ==================== MAIN ====================

def main():
    """Inicia el bot"""
    app = Application.builder().token(BOT_TOKEN).post_init(reprogramar_recordatorios).build()

    # Comandos
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("menu", show_menu))
    app.add_handler(CommandHandler("help", show_help))
    app.add_handler(CommandHandler("id", cmd_id))
    app.add_handler(CommandHandler("config", cmd_config))
    app.add_handler(CommandHandler("allow", cmd_allow))
    app.add_handler(CommandHandler("deny", cmd_deny))

    # Notas de voz (solo si ENABLE_VOICE=true en el .env)
    if ENABLE_VOICE:
        async def handle_audio(update: Update, context: ContextTypes.DEFAULT_TYPE):
            """Procesa notas de voz"""
            try:
                await update.message.reply_text("🎤 Procesando audio...")

                # Descargar archivo de voz
                file = await context.bot.get_file(update.message.voice.file_id)
                file_path = f"/tmp/audio_{update.effective_user.id}.ogg"
                await file.download_to_drive(file_path)

                # Transcribir
                transcript = await transcribe_audio(file_path)

                if transcript:
                    await update.message.reply_text(f"✅ Transcrito: {transcript}")
                    # Procesar como comando
                    await process_audio_command(update, context, transcript)
                else:
                    await update.message.reply_text("❌ No pude entender el audio. Intenta de nuevo.")

                # Limpiar
                os.remove(file_path) if os.path.exists(file_path) else None
            except Exception as e:
                logger.error(f"Error procesando audio: {e}")
                await update.message.reply_text(f"❌ Error: {str(e)}")

        app.add_handler(MessageHandler(filters.VOICE, handle_audio))

    # Botones
    app.add_handler(CallbackQueryHandler(button_handler))

    # Mensajes de texto
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text))

    print(f"🤖 {BOT_NAME} iniciado...")
    logger.info(f"{BOT_NAME} iniciado correctamente")
    app.run_polling()

if __name__ == "__main__":
    main()
