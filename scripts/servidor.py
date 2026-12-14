"""Sobe a API do Ledger com a página do chat.

Uso:
    python scripts/servidor.py [--host 127.0.0.1] [--port 8000]

Abre em http://127.0.0.1:8000. A configuração vem das variáveis de ambiente (e do .env):
PASTA_PROCESSADO, CADASTRO, PASTA_SAIDA, ANTHROPIC_API_KEY, MODELO, OLLAMA_HOST, LEDGER_MOTOR e
LEDGER_VISAO_FINANCEIRO=1 (o "Como decidi"; ver agente_comprovantes/api.py).

O mesmo servidor, direto pelo uvicorn:
    uvicorn agente_comprovantes.api:criar_app_do_ambiente --factory
"""

import argparse
import sys
from pathlib import Path

import uvicorn

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from agente_comprovantes.api import criar_app_do_ambiente  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1", help="0.0.0.0 para aceitar conexões de fora (Docker)")
    ap.add_argument("--port", type=int, default=8000)
    args = ap.parse_args()
    try:
        app = criar_app_do_ambiente()
    except FileNotFoundError as e:
        print(f"Não consegui abrir a base: {e}.", file=sys.stderr)
        print(
            "Monte a base com 'python scripts/atualizar_base.py', ou rode "
            "'python scripts/demo_dado_novo.py' para uma base de demonstração.",
            file=sys.stderr,
        )
        return 2
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    sys.exit(main())
