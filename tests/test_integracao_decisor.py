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


# Achados do teste manual no chat (Henrique Sales, Jurídico): "o mais recente", "o mais antigo"
# e as respostas com data ou valor completam o pedido original sem vazar rótulo.
HENRIQUE = "olá, preciso de um comprovante, de um pagamento via ted para Praça Logística ME"


@pytest.mark.parametrize(
    "resposta, protocolo",
    [
        ("o mais recente", "PAG-2026-130757"),  # TED, 25/09/2026, R$ 4.336,54
        ("o mais antigo", "PAG-2026-006583"),  # TED, 14/01/2026
        ("o primeiro", "PAG-2026-006583"),
        ("foi em 19/08", "PAG-2026-112630"),
        ("o valor foi 10.764,25", "PAG-2026-112630"),
    ],
)
def test_chat_henrique_na_base_real(avaliacao, resposta, protocolo):
    from agente_comprovantes import chat

    ferr, _ = avaliacao.carregar(reescritos=False)
    regras = chat.Motor(chat.REGRAS, "Regras", True)
    conversa = chat.Conversa("henrique.sales@empresa-ficticia.example")
    assert chat.atender(conversa, HENRIQUE, ferr, regras)["acao"] == "pedir_informacao"
    d = chat.atender(conversa, resposta, ferr, regras)
    assert (d["acao"], d["protocolo"]) == ("enviar", protocolo)
