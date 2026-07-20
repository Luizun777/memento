#!/usr/bin/env bash
# Instalador de Memento (bot de Telegram).
# Pensado para correr en un VPS o Raspberry Pi con Raspberry Pi OS / Debian / Ubuntu.
# Se puede volver a ejecutar sin problema si el entorno virtual o el servicio ya existen.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="${SCRIPT_DIR}/venv"
ENV_FILE="${SCRIPT_DIR}/.env"
SERVICE_NAME="memento"
TEMPLATE_FILE="${SCRIPT_DIR}/systemd/memento.service.template"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"

echo "=== Instalador de Memento ==="
echo "Directorio de instalacion: ${SCRIPT_DIR}"
echo

# --- Paso 1: dependencias del sistema -------------------------------------
echo "--- Paso 1/5: dependencias del sistema ---"
sudo apt-get update
sudo apt-get install -y python3 python3-venv python3-pip git
echo

# --- Paso 2: entorno virtual de Python -------------------------------------
echo "--- Paso 2/5: entorno virtual de Python ---"
if [ ! -d "${VENV_DIR}" ]; then
    echo "Creando entorno virtual en ${VENV_DIR}..."
    python3 -m venv "${VENV_DIR}"
else
    echo "El entorno virtual ya existe en ${VENV_DIR}, se reutiliza."
fi

# El script de activacion de venv referencia variables que pueden no estar
# definidas (como PS1) en un shell no interactivo; se desactiva -u solo para
# esta linea.
set +u
# shellcheck disable=SC1091
source "${VENV_DIR}/bin/activate"
set -u

echo "Actualizando pip..."
pip install --upgrade pip

echo "Instalando dependencias de Python (requirements.txt)..."
pip install -r "${SCRIPT_DIR}/requirements.txt"
echo

# --- Paso 3: configuracion (.env) ------------------------------------------
echo "--- Paso 3/5: configuracion (.env) ---"
echo "A continuacion se abrira el asistente interactivo de configuracion (setup.py)."
python3 "${SCRIPT_DIR}/setup.py"

if [ ! -f "${ENV_FILE}" ]; then
    echo "Error: no se encontro ${ENV_FILE} despues de ejecutar setup.py." >&2
    exit 1
fi
echo

# --- Paso 4: soporte de voz (opcional) -------------------------------------
echo "--- Paso 4/5: soporte de voz (opcional) ---"
ENABLE_VOICE_LINE="$(grep -E '^ENABLE_VOICE=' "${ENV_FILE}" || true)"
ENABLE_VOICE_VALUE="$(printf '%s' "${ENABLE_VOICE_LINE}" | tail -n1 | cut -d '=' -f2- | tr -d '[:space:]' | tr -d '"' | tr -d "'" | tr '[:upper:]' '[:lower:]')"

if [ "${ENABLE_VOICE_VALUE}" = "true" ]; then
    echo "ENABLE_VOICE=true detectado. Instalando dependencias de voz..."
    sudo apt-get update
    sudo apt-get install -y ffmpeg build-essential swig python3-dev

    if ! sudo apt-get install -y portaudio19-dev; then
        echo "portaudio19-dev no disponible en este sistema, probando con libpulse-dev..."
        sudo apt-get install -y libpulse-dev
    fi

    echo "Instalando dependencias de voz de Python (requirements-voice.txt)..."
    pip install -r "${SCRIPT_DIR}/requirements-voice.txt"
else
    echo "ENABLE_VOICE no esta activado, se omite la instalacion de dependencias de voz."
fi
echo

# --- Paso 5: servicio systemd -----------------------------------------------
echo "--- Paso 5/5: servicio systemd ---"
CURRENT_USER="$(whoami)"

echo "Generando unidad systemd a partir de ${TEMPLATE_FILE}..."
sed -e "s|{{SERVICE_USER}}|${CURRENT_USER}|g" \
    -e "s|{{INSTALL_DIR}}|${SCRIPT_DIR}|g" \
    "${TEMPLATE_FILE}" | sudo tee "${SERVICE_FILE}" > /dev/null

echo "Recargando systemd..."
sudo systemctl daemon-reload

echo "Habilitando e iniciando el servicio ${SERVICE_NAME}..."
sudo systemctl enable --now "${SERVICE_NAME}"
echo

echo "=== Instalacion completa ==="
echo "Ver estado del servicio:   systemctl status ${SERVICE_NAME}"
echo "Ver logs en vivo:          journalctl -u ${SERVICE_NAME} -f"
echo
echo "Para cambiar la configuracion puedes usar los comandos /config, /allow y /deny"
echo "directamente en Telegram, o editar el archivo .env y reiniciar el servicio con:"
echo "  sudo systemctl restart ${SERVICE_NAME}"
