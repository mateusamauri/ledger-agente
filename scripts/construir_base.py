"""Monta a base do zero (relendo todos os arquivos). Atalho para:

    python scripts/atualizar_base.py [pasta] --do-zero

Gera em data/processado/: registros.parquet, pagamentos.parquet, manifesto.parquet,
versao.json e qualidade_dados.md (copiado para docs/qualidade_dados.md).
"""

import sys

from atualizar_base import main

if __name__ == "__main__":
    sys.exit(main([*sys.argv[1:], "--do-zero"]))
