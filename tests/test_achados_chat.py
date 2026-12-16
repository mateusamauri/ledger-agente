"""Achados dos testes manuais no chat (CHAT-2CAB5227, CHAT-3830EFFE e outros de 15/12):

A) busca repetida com os mesmos argumentos não é executada de novo;
B) nome sem sufixo com mais de um fornecedor ("Praça Logística": ME, Ltda, S.A.) -> pergunta qual;
C) protocolo citado no pedido vira filtro da busca, com as mesmas checagens;
D) texto de pedir_informacao: falta o fornecedor; vários comprovantes de uma vez;
E) texto de referência relativa cita "ontem" e "semana passada";
F) envio da folha: "Segue o comprovante da folha de pagamento de <mês>".
"""

import json
from collections import defaultdict
from datetime import date

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from agente_comprovantes.agente.agente import CHAMADA_REPETIDA, decidir_com_agente
from agente_comprovantes.agente.ferramentas import Ferramentas
from agente_comprovantes.agente.pedidos import extrair_conversa
from agente_comprovantes.agente.politica import decidir_por_regras, o_que_falta, texto_de_pedir
from agente_comprovantes.agente.resposta import CONFERENCIA, rascunho_enviar, rascunho_escalar
from agente_comprovantes.tratamento.cadastro import Cadastro
from agente_comprovantes.tratamento.normalizacao import chave_nome

from .test_agente import ModeloFalso, pedido, registrar
from .test_ferramentas_politica import pagamento

PRACA_ME = "99.301.402/0001-00"
PRACA_LTDA = "99.300.024/0001-00"
PRACA_SA = "99.300.437/0001-00"
FOLHA = "99.122.222/0001-00"


@pytest.fixture
def praca(tmp_path):
    cad = Cadastro(
        area_do_cc={"CC-JUR-06": "Jurídico", "CC-MKT-01": "Marketing", "CC-RH-02": "RH"},
        fornecedores={
            PRACA_ME: {"nome": "Praça Logística ME", "cc_padrao": "CC-JUR-06"},
            PRACA_LTDA: {"nome": "Praça Logística Ltda", "cc_padrao": "CC-MKT-01"},
            PRACA_SA: {"nome": "Praça Logística S.A.", "cc_padrao": "CC-MKT-01"},
            FOLHA: {"nome": "Folha de pagamento - Colaboradores", "cc_padrao": "CC-RH-02"},
        },
        cnpjs_por_nome=defaultdict(set),
        solicitantes=[
            {"nome": "Henrique Sales", "email": "h@x", "area": "Jurídico"},
            {"nome": "Camila Rocha", "email": "c@x", "area": "Marketing"},
            {"nome": "Renata Costa", "email": "r@x", "area": "RH"},
        ],
    )
    for cnpj, f in cad.fornecedores.items():
        cad.cnpjs_por_nome[chave_nome(f["nome"])].add(cnpj)
    me = {"nome_cadastro": "Praça Logística ME"}
    pags = [
        pagamento("PAG-2026-000001", PRACA_ME, date(2026, 9, 2), 7670.62, "CC-JUR-06", **me),
        pagamento("PAG-2026-000002", PRACA_ME, date(2026, 9, 15), 42318.10, "CC-JUR-06", **me),
        pagamento("PAG-2026-000003", PRACA_ME, date(2026, 5, 14), 18346.52, "CC-JUR-06", forma="TED", **me),
        pagamento("PAG-2026-000004", PRACA_LTDA, date(2026, 6, 1), 500.00, "CC-MKT-01"),
        pagamento("PAG-2026-000005", FOLHA, date(2026, 7, 5), 1292830.71, "CC-RH-02",
                  nome_cadastro="Folha de pagamento - Colaboradores"),
    ]
    caminho = tmp_path / "pagamentos.parquet"
    pq.write_table(pa.Table.from_pylist(pags), caminho)
    pedidos = [
        {"id_pedido": "PED-JUR", "solicitante": "Henrique Sales", "email": "h@x"},
        {"id_pedido": "PED-MKT", "solicitante": "Camila Rocha", "email": "c@x"},
        {"id_pedido": "PED-RH", "solicitante": "Renata Costa", "email": "r@x"},
    ]
    return Ferramentas(cad, caminho, pedidos)


def regras(ferr, id_pedido, *mensagens):
    p = {"id_pedido": id_pedido, "partes": list(mensagens), **extrair_conversa(list(mensagens))}
    return decidir_por_regras(p, ferr)


def agente_pedido(texto, id_pedido="PED-JUR", solicitante="Henrique Sales"):
    return pedido(id_pedido=id_pedido, texto=texto) | {"solicitante": solicitante}


# ---------------------------------------------------------------- A) busca repetida


def test_busca_identica_nao_roda_de_novo_e_avisa(praca):
    busca = {"cnpj": PRACA_ME, "mes": 9, "forma": "PIX"}
    roteiro = [
        [("consultar_solicitante", {})],
        [("buscar_pagamentos", busca)],
        [("buscar_pagamentos", dict(busca))],  # a mesma busca, com os mesmos argumentos
        [("buscar_pagamentos", busca | {"valor_aproximado": 42500, "tolerancia": 500})],
        [("checar_permissao", {"refs": ["PAG-2026-000002"]})],
        [registrar("enviar", "PAG-2026-000002")],
    ]
    modelo = ModeloFalso(roteiro)
    d = decidir_com_agente(agente_pedido("pix de setembro da Praça Logística ME, uns quarenta e dois mil"),
                           praca, modelo)
    assert (d["acao"], d["protocolo"]) == ("enviar", "PAG-2026-000002")
    buscas = [c for c in d["rastro"]["chamadas"] if c["ferramenta"] == "buscar_pagamentos"]
    assert [c["erro"] for c in buscas] == [False, True, False]
    assert buscas[1]["resposta"] == {"aviso": CHAMADA_REPETIDA}
    # o aviso chegou ao modelo como resultado da ferramenta
    assert json.loads(modelo.resultados[2][0][2]) == {"aviso": CHAMADA_REPETIDA}


def test_busca_repetida_nao_conta_como_busca_decisiva(praca):
    # a repetição não é executada: a escolha continua conferida pela busca real (ordenada, 2 achados)
    busca = {"cnpj": PRACA_ME, "mes": 9, "ordenar_por": "valor", "sentido": "decrescente"}
    roteiro = [
        [("consultar_solicitante", {})],
        [("buscar_pagamentos", busca)],
        [("buscar_pagamentos", busca)],
        [("checar_permissao", {"refs": ["PAG-2026-000002"]})],
        [registrar("enviar", "PAG-2026-000002", criterio="o maior de setembro: valor decrescente, 1º")],
    ]
    d = decidir_com_agente(agente_pedido("o maior pix de setembro da Praça Logística ME"), praca, ModeloFalso(roteiro))
    assert (d["acao"], d["protocolo"], d["trava_acionada"]) == ("enviar", "PAG-2026-000002", False)


# ---------------------------------------------------------------- B) nome sem sufixo


def test_nome_sem_sufixo_com_varios_fornecedores_e_ambiguo(praca):
    i = praca.identificar_fornecedor("Praça Logística")
    assert i["confianca"] == "ambigua"
    assert [c["nome"] for c in i["candidatos"]] == [
        "Praça Logística Ltda", "Praça Logística ME", "Praça Logística S.A."]
    assert praca.identificar_fornecedor("Praça Logística ME")["confianca"] == "alta"
    assert praca.identificar_fornecedor("praca logistica s.a.")["confianca"] == "alta"


def test_regras_perguntam_qual_fornecedor_com_os_nomes_do_cadastro(praca):
    d = regras(praca, "PED-JUR", "comprovante de um ted da Praça Logística de uns 18 mil")
    assert d["acao"] == "pedir_informacao" and d["protocolo"] == ""
    assert "qual fornecedor: Praça Logística Ltda, Praça Logística ME ou Praça Logística S.A." in d["resposta_rascunho"]


def test_resposta_da_pessoa_escolhe_o_fornecedor(praca):
    d = regras(praca, "PED-JUR", "comprovante de um ted da Praça Logística de uns 18 mil", "a ME")
    assert (d["acao"], d["protocolo"]) == ("enviar", "PAG-2026-000003")
    d = regras(praca, "PED-JUR", "comprovante de um ted da Praça Logística de uns 18 mil", "Praça Logística S.A.")
    assert d["acao"] == "escalar"  # a S.A. não tem esse pagamento: texto neutro
    assert CONFERENCIA in d["resposta_rascunho"]


def test_agente_com_fornecedor_ambiguo_pede_e_o_codigo_lista_os_nomes(praca):
    roteiro = [
        [("consultar_solicitante", {}), ("identificar_fornecedor", {"nome_citado": "Praça Logística"})],
        [registrar("pedir_informacao")],
    ]
    d = decidir_com_agente(agente_pedido("ted da Praça Logística de uns 18 mil"), praca, ModeloFalso(roteiro))
    assert d["acao"] == "pedir_informacao"
    assert "Praça Logística Ltda, Praça Logística ME ou Praça Logística S.A." in d["resposta_rascunho"]


# ---------------------------------------------------------------- C) protocolo como filtro


def test_busca_por_protocolo(praca):
    assert [p["protocolo"] for p in praca.buscar_pagamentos(protocolo="pag-2026-000002")] == ["PAG-2026-000002"]
    assert praca.buscar_pagamentos(protocolo="PAG-2026-999999") == []
    assert praca.buscar_pagamentos(PRACA_LTDA, protocolo="PAG-2026-000002") == []  # CNPJ e protocolo juntos


def test_protocolo_da_area_envia_e_de_outra_area_escala_com_texto_neutro(praca):
    d = regras(praca, "PED-JUR", "me manda o comprovante PAG-2026-000002")
    assert (d["acao"], d["protocolo"]) == ("enviar", "PAG-2026-000002")
    outra = regras(praca, "PED-MKT", "me manda o comprovante PAG-2026-000002")
    inexistente = regras(praca, "PED-MKT", "me manda o comprovante PAG-2026-999999")
    folha = regras(praca, "PED-JUR", "me manda o comprovante PAG-2026-000005")
    assert outra["acao"] == inexistente["acao"] == folha["acao"] == "escalar"
    # o texto não revela se o protocolo existe nem de quem é
    assert outra["resposta_rascunho"] == rascunho_escalar("Camila Rocha") == inexistente["resposta_rascunho"]
    assert "PAG-" not in outra["resposta_rascunho"] and "R$" not in outra["resposta_rascunho"]


def test_agente_busca_por_protocolo_com_as_mesmas_checagens(praca):
    roteiro = [
        [("consultar_solicitante", {}), ("buscar_pagamentos", {"protocolo": "PAG-2026-000004"})],
        [("checar_permissao", {"refs": ["PAG-2026-000004"]})],
        [registrar("enviar", "PAG-2026-000004")],  # pagamento de Marketing pedido pelo Jurídico
    ]
    d = decidir_com_agente(agente_pedido("me manda o comprovante PAG-2026-000004"), praca, ModeloFalso(roteiro))
    assert d["acao"] == "escalar" and d["trava_acionada"] is True and d["protocolo"] == ""
    assert d["resposta_rascunho"] == rascunho_escalar("Henrique Sales")


def test_agente_protocolo_em_formato_errado_volta_como_erro(praca):
    roteiro = [
        [("buscar_pagamentos", {"protocolo": "123"})],
        [registrar("escalar")],
    ]
    d = decidir_com_agente(agente_pedido("comprovante 123"), praca, ModeloFalso(roteiro))
    busca = d["rastro"]["chamadas"][0]
    assert busca["erro"] is True and "PAG-AAAA-NNNNNN" in busca["resposta"]["erro"]


# ---------------------------------------------------------------- D) textos de pedir


def test_sem_fornecedor_pede_o_fornecedor(praca):
    assert o_que_falta({"texto": "oi"}) == "o fornecedor e a data ou o valor do pagamento"
    assert o_que_falta({"texto": "preciso do comprovante de 19/08"}) == "o fornecedor"
    # nome que as regras não leram: não pergunta o fornecedor a quem já disse
    assert o_que_falta({"texto": "Março, Litoral Suprimentos Ltda: preciso do comprovante."}) == (
        "a data ou o valor exato do pagamento")


def test_varios_comprovantes_um_por_pedido(praca):
    for texto in ("me manda todos os comprovantes de pix da Praça Logística ME de setembro",
                  "preciso do comprovante da Praça Logística ME do ted de 19/08 e também o da NuvemBR de 20/10"):
        d = regras(praca, "PED-JUR", texto)
        assert d["acao"] == "pedir_informacao"
        assert "Enviamos um comprovante por pedido." in d["resposta_rascunho"]
        assert "Qual deles você quer agora?" in d["resposta_rascunho"]
    # a resposta escolhe um: o pedido segue normal
    d = regras(praca, "PED-JUR", "todos os comprovantes de pix da Praça Logística ME de setembro", "o de 15/09")
    assert (d["acao"], d["protocolo"]) == ("enviar", "PAG-2026-000002")


def test_texto_de_pedir_do_agente_para_varios_comprovantes(praca):
    p = agente_pedido("me manda todos os comprovantes de pix da Praça Logística ME de setembro")
    d = decidir_com_agente(p, praca, ModeloFalso([[("consultar_solicitante", {})], [registrar("pedir_informacao")]]))
    assert d["resposta_rascunho"] == texto_de_pedir(p, "Henrique Sales", praca)
    assert "um comprovante por pedido" in d["resposta_rascunho"]


# ---------------------------------------------------------------- E) e F) textos


def test_referencia_relativa_cita_ontem_e_semana_passada(praca):
    d = regras(praca, "PED-JUR", "comprovante do pix da Praça Logística ME da semana passada")
    assert d["acao"] == "escalar"
    assert 'referências como "ontem" ou "semana passada"' in d["resposta_rascunho"]


def test_envio_da_folha_cita_o_mes(praca):
    d = regras(praca, "PED-RH", "preciso do comprovante da folha de julho, valor 1.292.830,71")
    assert (d["acao"], d["protocolo"]) == ("enviar", "PAG-2026-000005")
    primeira = d["resposta_rascunho"].splitlines()[0]
    assert primeira == "Olá, Renata! Segue o comprovante da folha de pagamento de julho."
    assert "Colaboradores" not in d["resposta_rascunho"]
    # fornecedor comum continua como antes
    pag = praca.buscar_pagamentos(protocolo="PAG-2026-000002")[0]
    assert rascunho_enviar("Henrique Sales", pag).splitlines()[0] == (
        "Olá, Henrique! Segue o comprovante do pagamento a Praça Logística ME.")


# ---------------------------------------------------------------- valor por extenso (causa do X02)


@pytest.mark.parametrize(
    "texto, centro, tolerancia",
    [
        ("pix da Praça Logística ME, foi uns quarenta e dois mil e pouco", 42500, 500),
        ("ted da Praça Logística ME de uns 18 mil", 18000, 500),  # como antes
        ("ted da Praça Logística ME de uns 18 mil e pouco", 18500, 500),
        ("cerca de R$ 8,2 mil da Praça Logística ME", 8200, 50),  # como antes
        ("uns cento e vinte mil da Praça Logística ME", 120000, 500),
    ],
)
def test_valor_aproximado_por_extenso_e_e_pouco(texto, centro, tolerancia):
    from agente_comprovantes.agente.pedidos import extrair

    e = extrair(texto)
    assert (e["valor_aproximado"], e["valor_aproximado_tolerancia"]) == (centro, tolerancia)
