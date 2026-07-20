#!/usr/bin/env bash
# Actualizador de Memento (bot de Telegram).
# Descarga los ultimos cambios, actualiza dependencias y reinicia el servicio.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="${SCRIPT_DIR}/venv"
ENV_FILE="${SCRIPT_DIR}/.env"
SERVICE_NAME="memento"

echo "=== Actualizador de Memento ==="

echo "--- Descargando cambios del repositorio ---"
git -C "${SCRIPT_DIR}" pull

if [ ! -d "${VENV_DIR}" ]; then
    echo "Error: no se encontro el entorno virtual en ${VENV_DIR}. Ejecuta install.sh primero." >&2
    exit 1
fi

echo "--- Actualizando dependencias de Python ---"
set +u
# shellcheck disable=SC1091
source "${VENV_DIR}/bin/activate"
set -u

pip install -r "${SCRIPT_DIR}/requirements.txt"

ENABLE_VOICE_VALUE=""
if [ -f "${ENV_FILE}" ]; then
    ENABLE_VOICE_LINE="$(grep -E '^ENABLE_VOICE=' "${ENV_FILE}" || true)"
    ENABLE_VOICE_VALUE="$(printf '%s' "${ENABLE_VOICE_LINE}" | tail -n1 | cut -d '=' -f2- | tr -d '[:space:]' | tr -d '"' | tr -d "'" | tr '[:upper:]' '[:lower:]')"
fi

if [ "${ENABLE_VOICE_VALUE}" = "true" ]; then
    echo "ENABLE_VOICE=true detectado, actualizando dependencias de voz..."
    pip install -r "${SCRIPT_DIR}/requirements-voice.txt"
fi

echo "--- Reiniciando el servicio ---"
sudo systemctl restart "${SERVICE_NAME}"

echo
echo "=== Actualizacion completa ==="
echo "Ver estado: systemctl status ${SERVICE_NAME}"
echo "Ver logs:   journalctl -u ${SERVICE_NAME} -f"
