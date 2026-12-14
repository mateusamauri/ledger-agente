#!/bin/sh
# Comandos da imagem: atualizar | lote | chat
set -e
comando="${1:-atualizar}"
[ $# -gt 0 ] && shift
case "$comando" in
  atualizar)
    # códigos de saída: 0 ok, 1 alerta (quarentena nova ou outra execução em curso), 2 bloqueada
    exec python scripts/atualizar_base.py "$@" ;;
  lote)
    : "${ANTHROPIC_API_KEY:?defina ANTHROPIC_API_KEY (-e ANTHROPIC_API_KEY)}"
    exec python scripts/rodar_agente.py --modelo "${MODELO:-claude-haiku-5-5}" "$@" ;;
  chat)
    # sem ANTHROPIC_API_KEY o chat usa o motor de regras; a chave fica só no contêiner
    exec streamlit run scripts/chat.py --server.address=0.0.0.0 --server.port=8501 --server.headless=true ;;
  *)
    echo "uso: atualizar [pasta] | lote [--paralelo N] | chat" >&2
    exit 64 ;;
esac
