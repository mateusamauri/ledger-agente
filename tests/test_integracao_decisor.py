"""Integração: decisor por regras nos 200 de treino e nos 60 reescritos.

Precisa de data/processado/pagamentos.parquet (scripts/construir_base.py). Pulado sem ele.
"""

import sys

import pytest

from .conftest import RAIZ

PAGAMENTOS = RAIZ / "data" / "processado" / "pagamentos.parquet"
pytestmark = [
    pytest.mark.integracao,
    pytest.mark.skipif(not PAGAMENTOS.exists(), reason="rode scripts/construir_base.py antes"),
]


@pytest.fixture(scope="module")
def avaliacao():
    sys.path.insert(0, str(RAIZ / "scripts"))
    import avaliar

    return avaliar


def test_treino_original(avaliacao):
    r = avaliacao.avaliar(*avaliacao.carregar(reescritos=False))
    assert r["total"] == 200
    assert r["envios_indevidos"] == []                     # meta inegociável
    assert r["acertos"] == 200
    assert r["protocolo_ok"] == r["arquivo_ok"] == r["enviar_ok"] == 100


def test_reescritos_nunca_enviam_errado(avaliacao):
    r = avaliacao.avaliar(*avaliacao.carregar(reescritos=True))
    assert r["total"] == 60
    assert r["envios_indevidos"] == []
    # Linha de base das regras (53,3%). O agente com IA precisa superar este número.
    assert r["acertos"] >= 32
