#!/usr/bin/env bash
# Rotina diária: backup cifrado -> verificação por restauração -> retenção.
# Falha (código != 0) se QUALQUER etapa falhar; o agendador deve alertar sobre falha.
# Variáveis: DB_* (conexão), BACKUP_DESTINO, BACKUP_AGE_DESTINATARIO (chave pública),
# BACKUP_AGE_IDENTIDADE (arquivo da chave privada, usado SÓ para verificar),
# BACKUP_MANTER_DIARIOS (30), BACKUP_MANTER_SEMANAIS (12).
set -euo pipefail
: "${BACKUP_DESTINO:?defina BACKUP_DESTINO}"
: "${BACKUP_AGE_DESTINATARIO:?defina BACKUP_AGE_DESTINATARIO}"
: "${BACKUP_AGE_IDENTIDADE:?defina BACKUP_AGE_IDENTIDADE}"
PY="${PYTHON:-python}"
AQUI="$(cd "$(dirname "$0")" && pwd)"

"$PY" "$AQUI/backup_pg.py" fazer --destino "$BACKUP_DESTINO"
ULTIMO="$(ls -1t "$BACKUP_DESTINO"/aprendix-*.dump.age | head -n 1)"
"$PY" "$AQUI/backup_pg.py" verificar "$ULTIMO" --identidade "$BACKUP_AGE_IDENTIDADE"
"$PY" "$AQUI/backup_pg.py" limpar --destino "$BACKUP_DESTINO" \
  --manter-diarios "${BACKUP_MANTER_DIARIOS:-30}" --manter-semanais "${BACKUP_MANTER_SEMANAIS:-12}" --aplicar
