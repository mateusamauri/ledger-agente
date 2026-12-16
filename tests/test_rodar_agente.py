"""Execução retomável dos 7.800 (scripts/rodar_agente.py), com o modelo falso."""

import json
import sys
from datetime import datetime

from .conftest import RAIZ
from .test_agente import ModeloFalso, registrar
from .test_ferramentas_politica import ferr  # noqa: F401  (fixture)

sys.path.insert(0, str(RAIZ / "scripts"))
import rodar_agente  # noqa: E402


def test_ler_rastros_ignora_linha_cortada_e_refaz_falhas(tmp_path):
    caminho = tmp_path / "rastros.jsonl"
    caminho.write_text(
        json.dumps({"id_pedido": "A", "falha": None}) + "\n"
        + json.dumps({"id_pedido": "B", "falha": "API 529"}) + "\n"
        + '{"id_pedido": "C", "fal',  # queda no meio da escrita
        encoding="utf-8",
    )
    assert set(rodar_agente.ler_rastros(caminho)) == {"A", "B"}
    assert set(rodar_agente.ler_rastros(caminho, refazer_falhas=True)) == {"A"}
    assert len(caminho.read_text(encoding="utf-8").splitlines()) == 1  # arquivo regravado limpo


def test_rodar_grava_um_rastro_por_pedido(tmp_path, ferr):  # noqa: F811
    class Modelo(ModeloFalso):
        def nova_conversa(self, *a):  # cada pedido começa um roteiro novo
            return ModeloFalso([[registrar("escalar", resposta="Olá! Encaminhado ao financeiro.")]])

    pedidos = [
        {"id_pedido": i, "canal": "csv", "data_hora": datetime(2026, 11, 1), "solicitante": "X", "texto": "t"}
        for i in ("PED-MKT", "PED-TEC", "PED-RH")
    ]
    caminho = tmp_path / "rastros.jsonl"
    rodar_agente.rodar(pedidos, ferr, Modelo([]), caminho, paralelo=3)
    feitos = rodar_agente.ler_rastros(caminho)
    assert set(feitos) == {"PED-MKT", "PED-TEC", "PED-RH"}
    assert all(r["decisao_final"]["acao"] == "escalar" for r in feitos.values())


def test_pedido_novo_e_processado_e_o_decidido_e_pulado(tmp_path):
    caminho = tmp_path / "rastros.jsonl"
    caminho.write_text(
        json.dumps({"id_pedido": "A", "falha": None, "versao_base": "v1"}) + "\n"
        + json.dumps({"id_pedido": "B", "falha": None, "versao_base": "v2"}) + "\n",
        encoding="utf-8",
    )
    feitos = rodar_agente.ler_rastros(caminho)
    assert rodar_agente.pendentes_de(["A", "B", "NOVO"], feitos) == ["NOVO"]

    # --reprocessar-versao-antiga: o decidido com a base antiga volta para a fila
    feitos = rodar_agente.ler_rastros(caminho, descartar=lambda r: r["versao_base"] != "v2")
    assert rodar_agente.pendentes_de(["A", "B", "NOVO"], feitos) == ["A", "NOVO"]


def _resumo(escalar, divergencias, pedidos=100):
    return {"pedidos": pedidos, "proporcao": {"escalar": escalar}, "proporcao_divergencias": divergencias}


def test_alerta_de_deriva_acima_de_10_pp():
    assert rodar_agente.alertas_de_deriva(None, _resumo(0.4, 0.05)) == []
    assert rodar_agente.alertas_de_deriva(_resumo(0.40, 0.05), _resumo(0.49, 0.14)) == []
    alertas = rodar_agente.alertas_de_deriva(_resumo(0.40, 0.05), _resumo(0.55, 0.20))
    assert len(alertas) == 2 and "40.0% para 55.0%" in alertas[0]
    # amostra pequena demais não dispara alerta
    assert rodar_agente.alertas_de_deriva(_resumo(0.4, 0.0), _resumo(0.9, 0.0, pedidos=5)) == []


def test_registrar_execucao_compara_com_a_anterior(tmp_path):
    caminho = tmp_path / "execucoes.jsonl"
    assert rodar_agente.registrar_execucao(_resumo(0.40, 0.05), caminho) == []
    assert rodar_agente.registrar_execucao(_resumo(0.70, 0.05), caminho) != []
    assert len(caminho.read_text(encoding="utf-8").splitlines()) == 2


def test_resumo_de_execucao_conta_acoes_travas_falhas_e_divergencias():
    def rastro(i, acao, trava=False, falha=None):
        return {"id_pedido": i, "falha": falha, "custo_usd": 0.001,
                "decisao_final": {"acao": acao, "protocolo": "", "trava_acionada": trava}}

    feitos = [rastro("A", "escalar"), rastro("B", "enviar", trava=True), rastro("C", "escalar", falha="x")]
    regras = {"A": {"acao": "escalar", "protocolo": ""}, "B": {"acao": "enviar", "protocolo": ""},
              "C": {"acao": "enviar", "protocolo": "PAG-1"}}
    r = rodar_agente.resumo_execucao(feitos, regras, "v9")
    assert (r["versao_base"], r["pedidos"], r["travas"], r["falhas"], r["divergencias"]) == ("v9", 3, 1, 1, 1)
    assert r["proporcao"]["escalar"] == round(2 / 3, 4)


def _p(id_pedido, texto):
    return {"id_pedido": id_pedido, "texto": texto}


def test_padrao_do_treino_escalar_de_outra_area_traz_o_pagamento(ferr):  # noqa: F811
    texto = "Preciso do comprovante de R$ 2.225,38 para a Litoral Comunicação S.A., feito em 2026-05-07."
    prot, arq = rodar_agente.referencias_do_padrao(_p("PED-TEC", texto), "escalar", ferr)
    assert prot.startswith("PAG-") and arq  # o pagamento encontrado, que Tech não pode receber


def test_padrao_do_treino_folha_fora_de_rh_traz_o_pagamento(ferr):  # noqa: F811
    texto = "Oi, preciso do comprovante do pagamento da folha de outubro."
    prot, arq = rodar_agente.referencias_do_padrao(_p("PED-MKT", texto), "escalar", ferr)
    assert prot and arq


def test_padrao_do_treino_nada_encontrado_ou_so_fornecedor_fica_vazio(ferr):  # noqa: F811
    inexistente = "Preciso do comprovante da Litoral Comunicação S.A. de 08/05/2026."
    assert rodar_agente.referencias_do_padrao(_p("PED-TEC", inexistente), "escalar", ferr) == ("", "")
    so_fornecedor = "Podem me mandar o comprovante da Litoral Comunicação S.A.?"
    assert rodar_agente.referencias_do_padrao(_p("PED-MKT", so_fornecedor), "pedir_informacao", ferr) == ("", "")


def test_padrao_do_treino_lista_corta_em_6_com_reticencias(monkeypatch):
    class Ferr:
        def consultar_solicitante(self, _):
            return {"area": "Marketing"}

    protocolos = [f"PAG-2026-{n:06d}" for n in (9, 3, 7, 1, 5, 2, 8)]
    monkeypatch.setattr(rodar_agente, "candidatos_do_pedido", lambda *_: [{"protocolo": p} for p in protocolos])
    prot, arq = rodar_agente.referencias_do_padrao(
        _p("X", "comprovante da Litoral Comunicação S.A. de maio"), "pedir_informacao", Ferr()
    )
    assert arq == ""
    assert prot == "PAG-2026-000001 | PAG-2026-000002 | PAG-2026-000003 | PAG-2026-000005 | " \
                   "PAG-2026-000007 | PAG-2026-000008 | ..."
