"""Ferramentas, política e resposta, com uma base de pagamentos pequena montada à mão."""

from collections import defaultdict
from datetime import date, datetime

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from agente_comprovantes.agente.ferramentas import Ferramentas, checar_permissao
from agente_comprovantes.agente.pedidos import extrair
from agente_comprovantes.agente.politica import aviso_de_atraso, decidir_por_regras, trava_final
from agente_comprovantes.agente.resposta import rascunho_enviar, validar_resposta, validar_sem_detalhes
from agente_comprovantes.tratamento.cadastro import Cadastro
from agente_comprovantes.tratamento.normalizacao import chave_nome

LITORAL = "99.301.506/0001-00"
PAMPA = "99.300.700/0001-00"
ARAUJO = "99.300.800/0001-00"
ESPECIAL = "99.120.220/0001-00"
FOLHA = "99.122.222/0001-00"
FORA = "99.300.005/0001-00"


def pagamento(protocolo, cnpj, data, valor, cc, **extra):
    base = {"protocolo": protocolo, "cnpj": cnpj, "data": data, "valor": valor, "cc": cc, "forma": "PIX",
            "favorecido": extra.pop("favorecido", "x"), "nome_cadastro": None, "cc_padrao_fornecedor": None,
            "conta_destino": "001/8932/33774-4", "codigo_barras": None, "arquivo": f"{protocolo}.xml",
            "marcas": [], "confiavel": True, "via": 1}
    base.update(extra)
    return base


@pytest.fixture
def ferr(tmp_path):
    cad = Cadastro(
        area_do_cc={"CC-MKT-01": "Marketing", "CC-TEC-01": "Tech", "CC-RH-02": "RH", "CC-PRD-01": "Produtos"},
        fornecedores={
            LITORAL: {"nome": "Litoral Comunicação S.A.", "cc_padrao": "CC-MKT-01"},
            PAMPA: {"nome": "Pampa Engenharia ME", "cc_padrao": "CC-TEC-01"},
            ARAUJO: {"nome": "Araújo & Costa Produções ME", "cc_padrao": "CC-MKT-01"},
            ESPECIAL: {"nome": "Pesquisa Mercado Faro Ltda", "cc_padrao": "CC-PRD-01"},
            FOLHA: {"nome": "Folha de pagamento - Colaboradores", "cc_padrao": "CC-RH-02"},
        },
        cnpjs_por_nome=defaultdict(set),
        solicitantes=[
            {"nome": "Camila Rocha", "email": "c@x", "area": "Marketing"},
            {"nome": "Aline Barros", "email": "a@x", "area": "Tech"},
            {"nome": "Renata Costa", "email": "r@x", "area": "RH"},
        ],
    )
    for cnpj, f in cad.fornecedores.items():
        cad.cnpjs_por_nome[chave_nome(f["nome"])].add(cnpj)
    pags = [
        pagamento("PAG-2026-000001", LITORAL, date(2026, 5, 7), 2225.38, "CC-MKT-01", conta_destino="001/1706/12631-5"),
        pagamento("PAG-2026-000002", LITORAL, date(2026, 5, 20), 990.00, "CC-MKT-01"),
        pagamento("PAG-2026-000003", PAMPA, date(2026, 5, 13), 8181.30, None, cc_padrao_fornecedor="CC-TEC-01",
                  marcas=["cc_ausente"]),
        pagamento("PAG-2026-000004", PAMPA, date(2026, 6, 1), 500.00, "CC-TEC-01", marcas=["valor_negativo"],
                  confiavel=False),
        pagamento("PAG-2026-000005", FOLHA, date(2026, 10, 5), 1572281.03, "CC-RH-02"),
        pagamento("PAG-2026-000006", FORA, date(2026, 3, 3), 100.00, None, favorecido="CERRADO SUPRIMENTOS S.A.",
                  marcas=["fornecedor_fora_cadastro", "cc_ausente"]),
        pagamento("PAG-2026-000007", ESPECIAL, date(2026, 4, 2), 3000.00, "CC-PRD-01"),
    ]
    caminho = tmp_path / "pagamentos.parquet"
    pq.write_table(pa.Table.from_pylist(pags), caminho)
    pedidos = [
        {"id_pedido": "PED-MKT", "solicitante": "Camila Rocha", "email": "c@x", "area": "Marketing",
         "solicitante_no_cadastro": True},
        {"id_pedido": "PED-TEC", "solicitante": "Aline Barros", "email": "a@x", "area": "Tech",
         "solicitante_no_cadastro": True},
        {"id_pedido": "PED-RH", "solicitante": "Renata Costa", "email": "r@x", "area": "RH",
         "solicitante_no_cadastro": True},
    ]
    return Ferramentas(cad, caminho, pedidos)


# ---------------------------------------------------------------- identificar_fornecedor

def test_nome_exato_ignora_acento_caixa_espacos(ferr):
    r = ferr.identificar_fornecedor("LITORAL  comunicacao S.A.")
    assert r["confianca"] == "alta" and r["candidatos"][0]["cnpj"] == LITORAL


def test_nome_curto_de_especial_por_palavra_inteira(ferr):
    assert ferr.identificar_fornecedor("Faro")["candidatos"][0]["cnpj"] == ESPECIAL
    assert ferr.identificar_fornecedor("Faróis Produções")["confianca"] == "nenhum"  # inexistente


def test_erro_de_digitacao_confirmado_e_alta(ferr):
    r = ferr.identificar_fornecedor("Pama Engenharia ME")
    assert r["confianca"] == "alta" and r["candidatos"][0]["cnpj"] == PAMPA


def test_inexistente_parecido_cai_na_zona_cinzenta(ferr):
    # "Marujo" ~ "Araujo" = 83,3 na primeira palavra, mas o nome inteiro não confirma
    assert ferr.identificar_fornecedor("Marujo Produções")["confianca"] == "baixa"


def test_coral_engenharia_nao_vira_fornecedor_real(ferr):
    assert ferr.identificar_fornecedor("Coral Engenharia")["confianca"] == "nenhum"


def test_fornecedor_fora_do_cadastro_e_reconhecido_pelos_pagamentos(ferr):
    r = ferr.identificar_fornecedor("Cerrado Suprimentos S.A.")
    assert r["confianca"] == "alta" and r["candidatos"][0]["cadastrado"] is False


# ---------------------------------------------------------------- buscar_pagamentos

def test_busca_por_filtros(ferr):
    assert len(ferr.buscar_pagamentos(LITORAL)) == 2
    assert len(ferr.buscar_pagamentos(LITORAL, mes=5)) == 2
    assert [p["protocolo"] for p in ferr.buscar_pagamentos(LITORAL, data=date(2026, 5, 7))] == ["PAG-2026-000001"]
    assert len(ferr.buscar_pagamentos(LITORAL, valor_exato=990.0)) == 1


def test_valor_aproximado_respeita_a_precisao_do_texto(ferr):
    # "8,2 mil" -> 8200 ± 50 aceita 8.181,30; "8,1 mil" -> 8100 ± 50 não aceita
    assert len(ferr.buscar_pagamentos(PAMPA, valor_aproximado=8200, tolerancia=50)) == 1
    assert len(ferr.buscar_pagamentos(PAMPA, valor_aproximado=8100, tolerancia=50)) == 0


def test_folha_busca_pelo_mes_de_referencia(ferr):
    assert len(ferr.buscar_pagamentos(folha=True, mes=10)) == 1
    assert len(ferr.buscar_pagamentos(folha=True, mes=9)) == 0


def test_busca_devolve_nao_confiaveis_marcados(ferr):
    (p,) = ferr.buscar_pagamentos(PAMPA, mes=6)
    assert p["confiavel"] is False


# ---------------------------------------------------------------- checar_permissao

def test_permissao(ferr):
    cad = ferr.cad
    litoral, pampa_sem_cc, folha, fora = (ferr.buscar_pagamentos(LITORAL, valor_exato=990.0)[0],
                                          ferr.buscar_pagamentos(PAMPA, mes=5)[0],
                                          ferr.buscar_pagamentos(folha=True, mes=10)[0],
                                          ferr.buscar_pagamentos(FORA)[0])
    assert checar_permissao(cad, "Marketing", litoral)["permitido"]
    assert not checar_permissao(cad, "Tech", litoral)["permitido"]
    assert checar_permissao(cad, "Tech", pampa_sem_cc)["permitido"]            # usa o CC padrão
    assert checar_permissao(cad, "Finanças", folha)["permitido"]
    assert not checar_permissao(cad, "Marketing", folha)["permitido"]          # regra 1
    assert not checar_permissao(cad, "Marketing", fora)["permitido"]           # fora do cadastro e sem CC


def test_consultar_solicitante(ferr):
    assert ferr.consultar_solicitante("PED-MKT") == {"nome": "Camila Rocha", "email": "c@x", "area": "Marketing"}
    assert ferr.consultar_solicitante("PED-NAO-EXISTE") is None


# ---------------------------------------------------------------- política

def decidir(ferr, id_pedido, texto):
    return decidir_por_regras({"id_pedido": id_pedido, **extrair(texto)}, ferr)


def test_enviar_pagamento_unico_da_area(ferr):
    d = decidir(ferr, "PED-MKT", "Preciso do comprovante de R$ 2.225,38 para a Litoral Comunicação S.A., feito em 2026-05-07.")
    assert (d["acao"], d["protocolo"], d["arquivo"]) == ("enviar", "PAG-2026-000001", "PAG-2026-000001.xml")
    assert "2631" not in d["resposta_rascunho"] and "final 6315" in d["resposta_rascunho"]


def test_outra_area_escala(ferr):
    d = decidir(ferr, "PED-TEC", "Preciso do comprovante de R$ 2.225,38 para a Litoral Comunicação S.A., feito em 2026-05-07.")
    assert d["acao"] == "escalar" and d["protocolo"] == ""


def test_varios_pagamentos_da_area_pede_informacao(ferr):
    d = decidir(ferr, "PED-MKT", "Podem me mandar o comprovante da Litoral Comunicação S.A.?")
    assert d["acao"] == "pedir_informacao" and "data ou o valor" in d["resposta_rascunho"]


def test_varios_pagamentos_de_outra_area_escala(ferr):
    assert decidir(ferr, "PED-TEC", "Podem me mandar o comprovante da Litoral Comunicação S.A.?")["acao"] == "escalar"


def test_saiu_ontem_escala(ferr):
    d = decidir(ferr, "PED-MKT", "preciso do comprovante do pagamento da Litoral Comunicação S.A. que saiu ontem.")
    assert d["acao"] == "escalar"


def test_confianca_baixa_e_nenhum_escalam(ferr):
    assert decidir(ferr, "PED-MKT", "Qual o comprovante da Marujo Produções?")["acao"] == "escalar"
    assert decidir(ferr, "PED-MKT", "Qual o comprovante da Coral Engenharia?")["acao"] == "escalar"


def test_pagamento_unico_nao_confiavel_escala(ferr):
    assert decidir(ferr, "PED-TEC", "Preciso do comprovante da Pampa Engenharia ME de junho.")["acao"] == "escalar"


def test_erro_de_digitacao_e_valor_aproximado_envia(ferr):
    d = decidir(ferr, "PED-TEC", "Podem mandar o comprovante da Pama Engenharia ME paga em 13 de maio? Foi cerca de R$ 8,2 mil.")
    assert d["acao"] == "enviar" and d["protocolo"] == "PAG-2026-000003"


def test_folha(ferr):
    assert decidir(ferr, "PED-RH", "Oi, preciso do comprovante do pagamento da folha de outubro.")["acao"] == "enviar"
    assert decidir(ferr, "PED-MKT", "Oi, preciso do comprovante do pagamento da folha de outubro.")["acao"] == "escalar"


def test_trava_final_bloqueia_envio_sem_permissao(ferr):
    # Simula um decisor (ex.: a IA) que tentou enviar o comprovante da Litoral para alguém de Tech.
    pag = ferr.buscar_pagamentos(LITORAL, valor_exato=990.0)[0]
    tentativa = {"id_pedido": "PED-TEC", "acao": "enviar", "protocolo": pag["protocolo"], "arquivo": pag["arquivo"],
                 "justificativa": "x", "resposta_rascunho": rascunho_enviar("Aline", pag), "pagamento": pag,
                 "identificacao": None, "trava_acionada": False}
    d = trava_final(tentativa, ferr)
    assert d["acao"] == "escalar" and d["trava_acionada"] and d["protocolo"] == ""


def test_trava_final_bloqueia_nao_confiavel(ferr):
    pag = ferr.buscar_pagamentos(PAMPA, mes=6)[0]
    tentativa = {"id_pedido": "PED-TEC", "acao": "enviar", "protocolo": pag["protocolo"], "arquivo": pag["arquivo"],
                 "justificativa": "x", "resposta_rascunho": rascunho_enviar("Aline", pag), "pagamento": pag,
                 "identificacao": None, "trava_acionada": False}
    assert trava_final(tentativa, ferr)["acao"] == "escalar"


# ---------------------------------------------------------------- resposta

def test_validador_de_resposta():
    pag = {"protocolo": "PAG-2026-000001", "data": date(2026, 5, 7), "valor": 2225.38,
           "conta_destino": "001/1706/12631-5", "codigo_barras": None}
    assert validar_resposta(rascunho_enviar("Camila Rocha", pag), pag) == []
    assert "mostra mais que os 4 últimos dígitos da conta" in validar_resposta("Conta 12631-5.", pag)
    assert any("linhas" in p for p in validar_resposta("a\nb\nc\nd\ne\nf", pag))
    boleto = {**pag, "conta_destino": None, "codigo_barras": "27321216251602049680340661525918481134145421638"}
    assert validar_resposta(rascunho_enviar("Camila", boleto), boleto) == []
    assert validar_resposta("Código: 27321216251602049680340661525918481134145421638", boleto)


# ---------------------------------------------------------------- base atrasada


NOV_2026 = date(2026, 11, 10)  # data dos pedidos do case


@pytest.mark.parametrize(
    ("data_ref", "mes", "pedido_em", "avisa"),
    [
        (date(2026, 11, 2), None, None, True),  # depois do fim da base
        (date(2026, 10, 29), None, None, True),  # dentro da folga de 3 dias
        (date(2026, 10, 27), None, None, False),
        (None, 10, NOV_2026, True),  # só o mês, e é o último mês da base
        (None, 11, NOV_2026, True),  # mês posterior à base
        (None, 9, NOV_2026, False),
        (None, 12, NOV_2026, False),  # "dezembro" pedido em novembro é dezembro de 2025
        (None, 10, None, False),  # sem a data do pedido não se sabe o ano
        (None, None, NOV_2026, False),
    ],
)
def test_aviso_de_atraso(data_ref, mes, pedido_em, avisa):
    aviso = aviso_de_atraso({"pagamentos_ate": "2026-10-31"}, data_ref, mes, pedido_em)
    assert (aviso is not None) == avisa
    if avisa:
        assert "31/10/2026" in aviso


def test_aviso_de_atraso_na_virada_do_ano():
    base_ate_janeiro = {"pagamentos_ate": "2027-01-31"}
    # pedido de dezembro (feito em janeiro): dezembro de 2026 < janeiro de 2027, sem aviso
    assert aviso_de_atraso(base_ate_janeiro, mes=12, pedido_em=date(2027, 1, 20)) is None
    # comparar só o mês (12 >= 1) daria aviso: era o erro
    assert aviso_de_atraso(base_ate_janeiro, mes=1, pedido_em=date(2027, 2, 3)) is not None
    # base até dezembro, pedido de dezembro feito em janeiro: avisa
    assert aviso_de_atraso({"pagamentos_ate": "2026-12-31"}, mes=12, pedido_em=date(2027, 1, 5)) is not None


def test_aviso_de_atraso_sem_versao_da_base():
    assert aviso_de_atraso({}, date(2026, 12, 1)) is None


def test_saiu_ontem_escala_com_aviso_de_atraso(ferr):
    ferr.info_base = {"pagamentos_ate": "2026-10-31"}
    texto = "Preciso do comprovante da Litoral Comunicação S.A. que saiu ontem."
    pedido = {"id_pedido": "PED-MKT", "data_hora": datetime(2026, 11, 10, 9, 0), **extrair(texto)}
    d = decidir_por_regras(pedido, ferr)
    assert d["acao"] == "escalar" and "pode ainda não ter chegado" in d["resposta_rascunho"]
    sem_data = decidir(ferr, "PED-MKT", texto)  # sem a data do pedido não dá para afirmar nada
    assert sem_data["acao"] == "escalar" and "pode ainda não ter chegado" not in sem_data["resposta_rascunho"]


# ---------------------------------------------------------------- sigilo: o texto não depende da busca
# O texto ao solicitante só pode depender do pedido e de regras públicas. Se dependesse da busca,
# comparar duas respostas revelaria se um pagamento existe (inclusive de outra área).


def test_outra_area_e_inexistente_na_mesma_data_dao_o_mesmo_texto(ferr):
    outra_area = decidir(ferr, "PED-TEC", "Preciso do comprovante da Litoral Comunicação S.A. de 07/05/2026.")
    inexistente = decidir(ferr, "PED-TEC", "Preciso do comprovante da Litoral Comunicação S.A. de 08/05/2026.")
    assert outra_area["acao"] == inexistente["acao"] == "escalar"
    assert outra_area["resposta_rascunho"] == inexistente["resposta_rascunho"]
    # a justificativa interna continua detalhada (e diferente)
    assert "pertence a Marketing" in outra_area["justificativa"]
    assert "Nenhum comprovante" in inexistente["justificativa"]


def test_tudo_que_depende_da_busca_recebe_o_mesmo_texto(ferr):
    textos = {
        # não confiável (PAG-4, Tech) x inexistente, mesma data
        decidir(ferr, "PED-TEC", "Preciso do comprovante da Pampa Engenharia ME de 01/06/2026.")["resposta_rascunho"],
        decidir(ferr, "PED-TEC", "Preciso do comprovante da Pampa Engenharia ME de 02/06/2026.")["resposta_rascunho"],
        # vários pagamentos, todos de outra área
        decidir(ferr, "PED-TEC", "Preciso do comprovante da Litoral Comunicação S.A. de maio.")["resposta_rascunho"],
        decidir(ferr, "PED-TEC", "Preciso do comprovante da Litoral Comunicação S.A. de julho.")["resposta_rascunho"],
    }
    assert textos == {
        "Olá, Aline! Recebemos seu pedido de comprovante.\n"
        "Seu pedido precisa de uma conferência do financeiro, que vai retornar em breve."
    }


def test_fornecedor_fora_do_cadastro_com_ou_sem_pagamentos_da_o_mesmo_texto(ferr):
    """Cerrado não está no cadastro, mas aparece nos pagamentos. Se o texto usasse os nomes dos
    pagamentos, ela não cairia no motivo 'fornecedor' e o texto revelaria que há pagamento."""
    com_pagamento = decidir(ferr, "PED-MKT", "Preciso do comprovante da Cerrado Suprimentos S.A. de 03/03/2026.")
    sem_pagamento = decidir(ferr, "PED-MKT", "Preciso do comprovante da Cerrado Suprimentos S.A. de 04/03/2026.")
    inventado = decidir(ferr, "PED-MKT", "Preciso do comprovante da Zênite Suprimentos S.A. de 03/03/2026.")
    assert {com_pagamento["acao"], sem_pagamento["acao"], inventado["acao"]} == {"escalar"}
    assert com_pagamento["resposta_rascunho"] == sem_pagamento["resposta_rascunho"] == inventado["resposta_rascunho"]
    assert "Não identificamos o fornecedor" in inventado["resposta_rascunho"]


@pytest.mark.parametrize(
    "id_pedido, texto, trecho",
    [
        ("PED-MKT", "Preciso do comprovante da folha de outubro.", "só podem ser enviados às áreas de RH e Finanças"),
        ("PED-MKT", "Preciso do comprovante da Litoral Comunicação S.A. que saiu ontem.", '"ontem"'),
        ("PED-MKT", "Preciso do comprovante da Coral Engenharia de 07/05/2026.", "Não identificamos o fornecedor"),
    ],
)
def test_motivos_explicaveis_decididos_antes_da_busca(ferr, id_pedido, texto, trecho):
    d = decidir(ferr, id_pedido, texto)
    assert d["acao"] == "escalar" and trecho in d["resposta_rascunho"]
    assert "conferência do financeiro" not in d["resposta_rascunho"]


def test_aviso_de_atraso_aparece_achando_ou_nao_o_pagamento(ferr):
    ferr.info_base = {"pagamentos_ate": "2026-05-08"}
    achou_outra_area = decidir(ferr, "PED-TEC", "Preciso do comprovante da Litoral Comunicação S.A. de 07/05/2026.")
    nao_achou = decidir(ferr, "PED-TEC", "Preciso do comprovante da Litoral Comunicação S.A. de 08/05/2026.")
    assert "pode ainda não ter chegado" in achou_outra_area["resposta_rascunho"]
    assert achou_outra_area["resposta_rascunho"] == nao_achou["resposta_rascunho"]


def test_pedir_informacao_nao_diz_quantos_pagamentos_existem(ferr):
    d = decidir(ferr, "PED-MKT", "Podem me mandar o comprovante da Litoral Comunicação S.A.?")
    assert d["acao"] == "pedir_informacao" and validar_sem_detalhes(d["resposta_rascunho"]) == []
    assert "2 pagamentos" not in d["resposta_rascunho"]


def test_validador_sem_detalhes():
    assert validar_sem_detalhes("Olá! Seu pedido foi encaminhado ao financeiro.") == []
    assert "cita protocolo" in validar_sem_detalhes("Era o PAG-2026-000001.")
    assert "cita valor" in validar_sem_detalhes("Achei um de R$ 990,00.")
    assert "cita valor" in validar_sem_detalhes("Achei um de 2.225,38.")
    assert "cita data" in validar_sem_detalhes("Foi pago em 07/05/2026.")
    assert "cita data" in validar_sem_detalhes("Foi pago em 2026-05-07.")
    assert "cita centro de custo" in validar_sem_detalhes("É do CC-MKT-01.")
    assert "cita centro de custo" in validar_sem_detalhes("O centro de custo é de outra área.")
    assert "conta pagamentos" in validar_sem_detalhes("Encontramos três pagamentos.")
    # a data da base, no aviso de atraso, é pública
    aviso = "A base está atualizada com pagamentos até 31/10/2026."
    assert validar_sem_detalhes(aviso, "31/10/2026") == [] and validar_sem_detalhes(aviso) == ["cita data"]


def test_trava_final_tambem_usa_o_texto_unico(ferr):
    pag = ferr.buscar_pagamentos(LITORAL, data=date(2026, 5, 7))[0]
    pedido = {"id_pedido": "PED-TEC", "texto": "Preciso do comprovante da Litoral Comunicação S.A. de 07/05/2026."}
    decisao = {"id_pedido": "PED-TEC", "acao": "enviar", "protocolo": pag["protocolo"], "arquivo": pag["arquivo"],
               "justificativa": "x", "resposta_rascunho": rascunho_enviar("Aline", pag), "pagamento": pag,
               "identificacao": None, "trava_acionada": False}
    d = trava_final(decisao, ferr, pedido)
    assert d["trava_acionada"] is True
    assert d["resposta_rascunho"] == decidir(ferr, "PED-TEC", pedido["texto"])["resposta_rascunho"]


# ---------------------------------------------------------------- ordenação e conferência da escolha


def _pag(prot, dia, valor=1000.0, confiavel=True):
    return {"protocolo": prot, "arquivo": f"{prot}.xml", "linha": 1,
            "data": date(2026, 9, dia) if dia else None, "valor": valor, "confiavel": confiavel}


def test_ordenar_por_data_e_valor_com_vazios_no_fim():
    from agente_comprovantes.agente.ferramentas import ordenar

    a, b, c = _pag("A", 10, 50.0), _pag("B", 25, None), _pag("C", None, 10.0)
    d = _pag("D", 25, 70.0)
    assert [p["protocolo"] for p in ordenar([a, b, c, d], "data", "decrescente")] == ["B", "D", "A", "C"]
    assert [p["protocolo"] for p in ordenar([a, b, c, d], "data")] == ["A", "B", "D", "C"]
    assert [p["protocolo"] for p in ordenar([a, b, c, d], "valor")] == ["C", "A", "D", "B"]


def test_buscar_pagamentos_ordena_e_recusa_ordem_desconhecida(ferr):
    datas = [p["data"].day for p in ferr.buscar_pagamentos(LITORAL, ordenar_por="data", sentido="decrescente")]
    assert datas == [20, 7]
    valores = [p["valor"] for p in ferr.buscar_pagamentos(LITORAL, ordenar_por="valor")]
    assert valores == [990.0, 2225.38]
    with pytest.raises(ValueError):
        ferr.buscar_pagamentos(LITORAL, ordenar_por="cc")
    with pytest.raises(ValueError):
        ferr.buscar_pagamentos(LITORAL, ordenar_por="data", sentido="aleatorio")


A, B, C = _pag("A", 10, 500.0), _pag("B", 25, 900.0), _pag("C", 17, 700.0)


def _escolha(achados, ordenar_por="data", sentido="decrescente", criterio="o mais recente"):
    return {"achados": achados, "ordenar_por": ordenar_por, "sentido": sentido, "criterio": criterio}


@pytest.mark.parametrize(
    "escolha, escolhido, problema",
    [
        (_escolha([B]), B, None),  # um só pagamento: nada a conferir
        (_escolha([A, B, C]), B, None),  # o mais recente
        (_escolha([A, B, C], sentido="crescente", criterio="o mais antigo"), A, None),
        (_escolha([A, B, C], criterio="o penúltimo"), C, None),  # 2º por data decrescente
        (_escolha([A, B, C], "valor", "decrescente", "o maior"), B, None),
        (_escolha([A, B, C], criterio=""), B, "sem registrar o critério"),
        (_escolha([A, B, C], ordenar_por=None), B, "sem ordenação"),
        (_escolha([A, B, _pag("X", 28, confiavel=False)]), B, "não confiável no extremo"),
        (_escolha([A, B, _pag("X", 25, confiavel=False)]), B, "não confiável no extremo"),  # empate
        (_escolha([A, B, _pag("X", 3, confiavel=False)]), B, None),  # do outro lado: não conta
        (_escolha([A, B, _pag("S", None, confiavel=False)]), B, None),  # sem data: sem posição
        (_escolha([A, B, _pag("D", 25)]), B, "empatado com o escolhido"),
        (_escolha([A, B, _pag("Z", 12, 0.0, confiavel=False)], "valor", "crescente", "o menor"), A,
         "não confiável no extremo"),
        (_escolha([A, B, _pag("N", None)], criterio="o mais recente"), _pag("N", None), "não tem data"),
    ],
)
def test_problemas_da_escolha(escolha, escolhido, problema):
    from agente_comprovantes.agente.politica import problemas_da_escolha

    problemas = problemas_da_escolha(escolha, escolhido)
    if problema is None:
        assert problemas == []
    else:
        assert any(problema in p for p in problemas), problemas
