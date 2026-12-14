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
    # a API e a página do chat; sem ANTHROPIC_API_KEY usa o motor de regras; a chave fica só no contêiner
    exec python scripts/servidor.py --host 0.0.0.0 --port 8000 ;;
  *)
    echo "uso: atualizar [pasta] | lote [--paralelo N] | chat" >&2
    exit 64 ;;
esac
