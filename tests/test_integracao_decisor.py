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


# Achados do teste manual no chat (Henrique Sales, Jurídico, TED para Praça Logística ME).
HENRIQUE = "olá, preciso de um comprovante, de um pagamento via ted para Praça Logística ME"
EMAIL_HENRIQUE = "henrique.sales@empresa-ficticia.example"
PRACA = "99.301.402/0001-00"


@pytest.mark.parametrize(
    "resposta, protocolo",
    [("foi em 19/08", "PAG-2026-112630"), ("o valor foi 10.764,25", "PAG-2026-112630")],
)
def test_regras_completam_com_data_ou_valor(avaliacao, resposta, protocolo):
    from agente_comprovantes import chat

    ferr, _ = avaliacao.carregar(reescritos=False)
    regras = chat.Motor(chat.REGRAS, "Regras", True)
    conversa = chat.Conversa(EMAIL_HENRIQUE)
    assert chat.atender(conversa, HENRIQUE, ferr, regras)["acao"] == "pedir_informacao"
    d = chat.atender(conversa, resposta, ferr, regras)
    assert (d["acao"], d["protocolo"]) == ("enviar", protocolo)


def _turno_criterio(forma, ordenar_por, sentido, protocolo, criterio):
    from .test_chat import registrar_decisao

    return [
        [("identificar_fornecedor", {"nome_citado": "Praça Logística ME"})],
        [("buscar_pagamentos", {"cnpj": PRACA, "forma": forma, "ordenar_por": ordenar_por, "sentido": sentido})],
        [("checar_permissao", {"refs": [protocolo]})],
        [registrar_decisao("enviar", protocolo, "Segue.", criterio=criterio)],
    ]


def _conversa_com_modelo_falso(avaliacao, respostas, roteiros):
    from agente_comprovantes import chat

    from .test_chat import ModeloFalso, registrar_decisao

    ferr, _ = avaliacao.carregar(reescritos=False)
    ia = chat.Motor(chat.CLAUDE, "Claude (falso)", True, modelo="falso")
    roteiro = [[registrar_decisao("pedir_informacao")]] + [t for r in roteiros for t in r]
    modelo = ModeloFalso(roteiro)
    conversa = chat.Conversa(EMAIL_HENRIQUE)
    d = chat.atender(conversa, HENRIQUE, ferr, ia, modelo)
    assert d["acao"] == "pedir_informacao"
    for resposta in respostas:
        d = chat.atender(conversa, resposta, ferr, ia, modelo)
    return d


@pytest.mark.parametrize(
    "resposta, ordenar_por, sentido, protocolo",
    [
        ("o mais antigo", "data", "crescente", "PAG-2026-006583"),  # 14/01/2026
        ("o de maior valor", "valor", "decrescente", "PAG-2026-065389"),  # R$ 18.346,52
        ("o penúltimo", "data", "decrescente", "PAG-2026-126762"),  # 17/09
    ],
)
def test_criterio_aponta_um_pagamento_e_envia(avaliacao, resposta, ordenar_por, sentido, protocolo):
    d = _conversa_com_modelo_falso(
        avaliacao, [resposta], [_turno_criterio("TED", ordenar_por, sentido, protocolo, resposta)]
    )
    assert (d["acao"], d["protocolo"], d["trava_acionada"]) == ("enviar", protocolo, False)


@pytest.mark.parametrize("protocolo", ["PAG-2026-027096", "PAG-2026-037303"])
def test_menor_valor_e_registro_nao_confiavel_e_a_trava_escala(avaliacao, protocolo):
    """O menor TED é um registro não confiável de R$ 0,00 (PAG-2026-027096). Mesmo um modelo que
    o ignore e escolha o menor confiável (PAG-2026-037303) é barrado pelo código."""
    roteiro = _turno_criterio("TED", "valor", "crescente", protocolo, "o de menor valor")
    d = _conversa_com_modelo_falso(avaliacao, ["o de menor valor"], [roteiro])
    assert d["acao"] == "escalar" and d["trava_acionada"] is True


def test_mais_recente_e_depois_correcao_para_pix(avaliacao):
    """Depois do envio a conversa fica aberta; "não, foi pix" troca a forma. O PIX sem data
    (PAG-2026-049096, não confiável) não tem posição na ordem e não impede o envio."""
    d = _conversa_com_modelo_falso(
        avaliacao,
        ["o mais recente", "não, foi pix"],
        [
            _turno_criterio("TED", "data", "decrescente", "PAG-2026-130757", "o mais recente"),
            _turno_criterio("PIX", "data", "decrescente", "PAG-2026-147920", "o mais recente, em PIX"),
        ],
    )
    assert (d["acao"], d["protocolo"], d["trava_acionada"]) == ("enviar", "PAG-2026-147920", False)
