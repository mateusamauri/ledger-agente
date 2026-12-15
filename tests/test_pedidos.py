"""Leitura dos canais e extração por regras, com os modelos de frase vistos na base."""

import json
from datetime import date, datetime

import pytest

from agente_comprovantes.pedidos import extrair, ler_pedidos

# ---------------------------------------------------------------- extração


@pytest.mark.parametrize("texto, esperado", [
    ("Oi, preciso do comprovante do pagamento de 1.170,99 para a Costa & Ribeiro Comércio ME, feito em 1 de janeiro.",
     {"fornecedor_citado": "Costa & Ribeiro Comércio ME", "valor_exato": 1170.99, "data": date(2026, 1, 1)}),
    ("Bom dia! Podem me enviar o comprovante do pix para Praça Serviços S.A. do 16/10? O valor foi 27.907,02.",
     {"fornecedor_citado": "Praça Serviços S.A.", "forma": "PIX", "data": date(2026, 10, 16),
      "valor_exato": 27907.02}),
    ("Pessoal, consegue o comprovante daquele pagamento de R$ 4.281,74 pra Tavares & Bastos Telecom EPP?",
     {"fornecedor_citado": "Tavares & Bastos Telecom EPP", "valor_exato": 4281.74}),
    ("Oi, preciso do comprovante do pagamento de R$ 2.225,38 para a Cais Representações Ltda, feito em 2026-05-07.",
     {"fornecedor_citado": "Cais Representações Ltda", "data": date(2026, 5, 7), "mes": 5}),
    ("Preciso do comprovante da Mosaico Consultoria ME (3.071,40) para a prestação de contas.",
     {"fornecedor_citado": "Mosaico Consultoria ME", "valor_exato": 3071.40}),
    ("Preciso do comprovante de pagamento do fornecedor Topázio Sistemas Ltda, é urgente.",
     {"fornecedor_citado": "Topázio Sistemas Ltda"}),
    ("Podem enviar o comprovante da Pinheiro & Barbosa Produções Ltda referente a julho?",
     {"fornecedor_citado": "Pinheiro & Barbosa Produções Ltda", "mes": 7, "data": None}),
    ("Oi! Qual o comprovante da NuvemBR?", {"fornecedor_citado": "NuvemBR"}),
    ("Preciso do comprovante do pagamento da Dados & Co de maio, no valor de 12.345,67.",
     {"fornecedor_citado": "Dados & Co", "mes": 5, "valor_exato": 12345.67}),
    ("Podem enviar o comprovante do pagamento para a Coral Engenharia? Foi em outubro.",
     {"fornecedor_citado": "Coral Engenharia", "mes": 10}),
])
def test_modelos_de_frase(texto, esperado):
    achado = extrair(texto)
    for campo, valor in esperado.items():
        assert achado[campo] == valor, campo
    assert achado["lido_por_regras"], achado["motivos_nao_lido"]


def test_valor_aproximado_fica_separado_do_exato():
    a = extrair("Podem mandar o comprovante da Maré Materiais Ltda paga em 2026-05-04? Foi cerca de R$ 28,7 mil.")
    assert a["valor_aproximado"] == 28700.0 and a["valor_exato"] is None
    assert a["data"] == date(2026, 5, 4)
    b = extrair("Preciso do comprovante do pagamento da Orbitl Comunicação Ltda, de 2026-08-10, uns R$ 15,4 mil.")
    assert b["valor_aproximado"] == 15400.0 and b["fornecedor_citado"] == "Orbitl Comunicação Ltda"


def test_folha_o_numero_e_mes_de_referencia_nao_data():
    a = extrair("Bom dia! Podem enviar o comprovante da folha de pagamento de 10/2026? Valor 1.292.830,71.")
    assert a["folha"] and a["mes"] == 10 and a["data"] is None
    assert a["valor_exato"] == 1292830.71 and a["fornecedor_citado"] is None
    b = extrair("Oi, preciso do comprovante do pagamento da folha de outubro, no valor de R$ 1.254.723,42.")
    assert b["folha"] and b["mes"] == 10 and b["lido_por_regras"]


def test_ontem_e_referencia_relativa_nao_vira_data():
    a = extrair("bom dia, preciso do comprovante do pagamento da Ribeiro & Cavalcanti Suprimentos Ltda que saiu ontem.")
    assert a["referencia_relativa"] == "ontem" and a["data"] is None and a["mes"] is None
    assert a["fornecedor_citado"] == "Ribeiro & Cavalcanti Suprimentos Ltda"


def test_texto_fora_dos_modelos_vai_para_o_modelo_de_linguagem():
    a = extrair("Preciso daquele comprovante, lembra? aquele de uns 3 pagamentos atrás.")
    assert not a["lido_por_regras"]
    assert "sem_fornecedor" in a["motivos_nao_lido"]
    assert "numero_nao_interpretado" in a["motivos_nao_lido"]


def test_data_impossivel_e_marcada():
    a = extrair("Podem mandar o comprovante da Maré Materiais Ltda paga em 31/04?")
    assert a["data"] is None and "data_impossivel" in a["motivos_nao_lido"]


# ---------------------------------------------------------------- leitura dos canais

EML = """From: Renata Costa <renata.costa@empresa-ficticia.example>
To: financeiro@empresa-ficticia.example
Subject: Comprovante - urgente
Date: Mon, 09 Nov 2026 15:56:00 -0300
MIME-Version: 1.0
Content-Type: text/plain; charset=UTF-8

Olá, time financeiro,

Bom dia! Podem me enviar o comprovante do pix para Estrela Representações EPP do 16/09? O valor foi 18.227,78.

Obrigado,
Renata Costa
RH
"""


def test_le_os_tres_canais_no_formato_unico(tmp_path, cadastro):
    (tmp_path / "emails").mkdir()
    (tmp_path / "pedidos.csv").write_text(
        "id_pedido,data_hora,solicitante,email,area,texto\n"
        'PED-0010,2026-11-25 14:45,Camila Rocha,camila.rocha@empresa-ficticia.example,Marketing,'
        '"Oi, preciso do comprovante, feito em 1 de janeiro."\n', encoding="utf-8")
    (tmp_path / "slack_export.json").write_text(json.dumps({"messages": [
        {"pedido_id": "PED-0004", "ts": "1794859380.644030", "user": "U012FICT12",
         "user_name": "Renata Costa", "text": "Preciso do comprovante da Orbitl Comunicação Ltda."}]}),
        encoding="utf-8")
    (tmp_path / "emails" / "PED-0001.eml").write_text(EML, encoding="utf-8")

    pedidos = ler_pedidos(tmp_path, cadastro)
    assert [p["id_pedido"] for p in pedidos] == ["PED-0001", "PED-0004", "PED-0010"]
    eml, slack, csv_ = pedidos
    assert (eml["canal"], eml["solicitante"], eml["area"]) == ("email", "Renata Costa", "RH")
    assert eml["data_hora"] == datetime(2026, 11, 9, 15, 56)
    # só a mensagem, sem saudação nem assinatura
    assert eml["texto"].startswith("Bom dia! Podem me enviar") and "Obrigado" not in eml["texto"]
    assert eml["area_informada"] == "RH"
    assert (slack["canal"], slack["area"]) == ("slack", "RH")  # área do cadastro, pelo id do Slack
    assert slack["data_hora"].year == 2026
    assert (csv_["canal"], csv_["area"], csv_["solicitante_no_cadastro"]) == ("csv", "Marketing", True)


# ---------------------------------------------------------------- conversa: cada mensagem lida sozinha

HENRIQUE = "olá, preciso de um comprovante, de um pagamento via ted para Praça Logística ME"


@pytest.mark.parametrize(
    "resposta, campo, valor",
    [
        ("o mais recente", "ordem", "mais_recente"),
        ("o mais antigo", "ordem", "mais_antigo"),
        ("foi em 19/08", "data", date(2026, 8, 19)),
        ("o valor foi 10.764,25", "valor_exato", 10764.25),
    ],
)
def test_resposta_da_pessoa_nao_vaza_para_o_fornecedor(resposta, campo, valor):
    """Achado no teste manual: com o texto juntado ("...ME\nComplemento: o mais recente"), o
    extrator lia o fornecedor como "Praça Logística ME Complemento"."""
    from agente_comprovantes.pedidos import extrair_conversa

    c = extrair_conversa([HENRIQUE, resposta])
    assert c["fornecedor_citado"] == "Praça Logística ME" and c["forma"] == "TED"
    assert c[campo] == valor and c["lido_por_regras"] is True


def test_resposta_completa_o_pedido_sem_apagar_o_original():
    from agente_comprovantes.pedidos import extrair_conversa

    c = extrair_conversa(["Comprovante da Brisa Gráfica Ltda de março?", "foi em 19/08", "o mais recente"])
    assert c["fornecedor_citado"] == "Brisa Gráfica Ltda"
    assert c["data"] == date(2026, 8, 19) and c["mes"] == 8  # a data dita depois manda no mês
    assert c["ordem"] == "mais_recente"


@pytest.mark.parametrize(
    "texto, ordem",
    [
        ("o mais recente da Brisa Gráfica Ltda", "mais_recente"),
        ("o último pagamento da Brisa Gráfica Ltda", "mais_recente"),
        ("o mais novo da Brisa Gráfica Ltda", "mais_recente"),
        ("o mais antigo da Brisa Gráfica Ltda", "mais_antigo"),
        ("o primeiro pagamento da Brisa Gráfica Ltda", "mais_antigo"),
        ("o mais velho da Brisa Gráfica Ltda", "mais_antigo"),
        ("a última TED pra Brisa Gráfica Ltda", "mais_recente"),
    ],
)
def test_ordem_nao_e_referencia_relativa(texto, ordem):
    c = extrair(texto)
    assert c["ordem"] == ordem and c["referencia_relativa"] is None and c["data"] is None
    assert c["fornecedor_citado"] == "Brisa Gráfica Ltda"


@pytest.mark.parametrize(
    "texto",
    [
        "pagamento da primeira semana de março da Brisa Gráfica Ltda",
        "pagamento de primeiro de abril da Brisa Gráfica Ltda",
        "pagamento do último dia do mês da Brisa Gráfica Ltda",
        "pagamento da primeira quinzena de maio da Brisa Gráfica Ltda",
    ],
)
def test_primeiro_e_ultimo_de_periodo_nao_sao_ordem(texto):
    assert extrair(texto)["ordem"] is None
