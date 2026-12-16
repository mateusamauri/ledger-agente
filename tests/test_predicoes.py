"""O entregável saida/predicoes.csv: cabeçalho do case, montagem pelo código e auditoria no arquivo real.

Os testes sobre o arquivo real são pulados se ele (ou a base) não existir na máquina.
"""

import csv
import sys

import pytest

from .conftest import RAIZ

sys.path.insert(0, str(RAIZ / "scripts"))
import auditar_predicoes as aud  # noqa: E402
import rodar_agente  # noqa: E402

# exatamente como no enunciado do site do case: ordem e grafia (maiúsculas misturadas)
CABECALHO_DO_CASE = ["Id_pedido", "acao", "Protocolo", "Arquivo", "Justificativa", "resposta_rascunho"]
ACOES = {"enviar", "pedir_informacao", "escalar"}
PREDICOES = RAIZ / "saida" / "predicoes.csv"
PAGAMENTOS = RAIZ / "data" / "processado" / "pagamentos.parquet"
real = pytest.mark.skipif(not PREDICOES.exists(), reason="saida/predicoes.csv não gerado nesta máquina")


def _rastro(acao="escalar", justificativa="", chamadas=None, protocolo="", arquivo=""):
    return {
        "decisao_final": {"acao": acao, "protocolo": protocolo, "arquivo": arquivo,
                          "justificativa": justificativa, "resposta_rascunho": "Olá!"},
        "chamadas": chamadas or [],
    }


def test_cabecalho_gravado_e_o_do_case(tmp_path):
    assert rodar_agente.COLUNAS_PREDICAO == CABECALHO_DO_CASE
    caminho = rodar_agente.gravar_predicoes(["PED-1"], {"PED-1": _rastro(justificativa="ok")}, tmp_path / "p.csv")
    with open(caminho, encoding="utf-8", newline="") as f:
        assert next(csv.reader(f)) == CABECALHO_DO_CASE


def test_justificativa_vazia_do_modelo_e_preenchida_pelo_codigo_a_partir_do_rastro():
    chamadas = [
        {"ferramenta": "identificar_fornecedor", "argumentos": {"nome_citado": "Ondas Transportes"},
         "resposta": {"confianca": "nenhum", "metodo": "nenhuma primeira palavra com nota >= 80", "candidatos": []},
         "erro": False},
        {"ferramenta": "registrar_decisao", "argumentos": {}, "resposta": {"ok": True}, "erro": False},
    ]
    texto = rodar_agente.justificativa_do_rastro(_rastro(justificativa="\n", chamadas=chamadas))
    assert texto.startswith("Justificativa preenchida pelo código")
    assert "identificar_fornecedor" in texto and "confiança nenhum" in texto
    assert rodar_agente.justificativa_do_rastro(_rastro(justificativa="")).startswith("Justificativa preenchida")
    assert rodar_agente.justificativa_do_rastro(_rastro(justificativa=" motivo ")) == "motivo"


def test_linha_de_predicao_leva_cada_campo_para_a_coluna_do_case():
    r = _rastro(acao="enviar", justificativa="único", protocolo="PAG-1", arquivo="a.xml")
    assert rodar_agente.linha_de_predicao("PED-9", r) == {
        "Id_pedido": "PED-9", "acao": "enviar", "Protocolo": "PAG-1", "Arquivo": "a.xml",
        "Justificativa": "único", "resposta_rascunho": "Olá!",
    }


# ---------------------------------------------------------------- o arquivo real


@real
def test_arquivo_real_tem_o_cabecalho_do_case_e_as_8000_linhas():
    with open(PREDICOES, encoding="utf-8", newline="") as f:
        leitor = csv.DictReader(f)
        assert leitor.fieldnames == CABECALHO_DO_CASE
        linhas = list(leitor)
    assert len(linhas) == 8000 and len({r["Id_pedido"] for r in linhas}) == 8000
    assert {r["acao"] for r in linhas} <= ACOES
    assert all(r["Justificativa"].strip() for r in linhas)  # nenhuma Justificativa vazia
    assert all(r["resposta_rascunho"].strip() for r in linhas)
    for r in linhas:
        if r["acao"] == "enviar":
            assert r["Protocolo"].startswith("PAG-") and "|" not in r["Protocolo"] and r["Arquivo"], r
        elif r["acao"] == "pedir_informacao":  # vazio ou a lista de candidatos, sem arquivo
            assert r["Arquivo"] == "" and (r["Protocolo"] == "" or " | " in r["Protocolo"]), r
        else:  # escalar: vazio ou o pagamento encontrado que a área não pode receber
            assert bool(r["Protocolo"]) == bool(r["Arquivo"]) and "|" not in r["Protocolo"], r


@real
@pytest.mark.skipif(
    not (RAIZ / "data" / "base_candidato" / "treino" / "respostas_treino.csv").exists(), reason="sem a base"
)
def test_arquivo_real_segue_o_padrao_do_treino_em_acao_protocolo_e_arquivo():
    """Nos 200 de treino, acao + Protocolo + Arquivo iguais ao gabarito. Os 5 que faltam listam
    candidatos que a base não tem (registro perdido) ou sem data (não dá para pôr no mês)."""
    with open(PREDICOES, encoding="utf-8", newline="") as f:
        pred = {r["Id_pedido"]: r for r in csv.DictReader(f)}
    with open(RAIZ / "data" / "base_candidato" / "treino" / "respostas_treino.csv", encoding="utf-8") as f:
        gab = list(csv.DictReader(f))
    iguais = [g["id_pedido"] for g in gab
              if (pred[g["id_pedido"]]["acao"], pred[g["id_pedido"]]["Protocolo"], pred[g["id_pedido"]]["Arquivo"])
              == (g["acao"], g["protocolo"], g["arquivo"])]
    assert len(iguais) >= 195


@real
@pytest.mark.skipif(not PAGAMENTOS.exists(), reason="rode scripts/construir_base.py antes")
def test_arquivo_real_passa_na_auditoria_sem_vazamento():
    pags, contagem = aud.carregar_pagamentos(PAGAMENTOS)
    r = aud.auditar(
        aud.ler_predicoes(PREDICOES),
        pags,
        contagem,
        aud.carregar_cadastro(RAIZ / "data" / "base_candidato" / "centros_de_custo.xlsx"),
        aud.carregar_remetentes(RAIZ / "data" / "processado" / "pedidos.parquet"),
    )
    assert r["violacoes"] == []  # nenhum envio a quem não pode receber
    assert r["problemas"] == []  # nenhuma conta completa, código de barras ou resposta longa


def test_justificativa_com_restos_de_marcacao_e_limpa():
    sujo = 'Pagamento único, CC-TEC-07 é de Tech.</justificativa>\n<parameter name="resposta">Olá, Ana!'
    assert rodar_agente.justificativa_do_rastro(_rastro(justificativa=sujo)) == (
        "Pagamento único, CC-TEC-07 é de Tech.")
    # o "Critério: ..." que o código acrescentou no envio fica; a marcação dentro dele sai
    criterio = 'o mais recente: data decrescente, 1º</criterio>'
    r = _rastro(justificativa=f'Escolhido.</justificativa><parameter name="criterio">x Critério: {criterio}')
    r["decisao_do_modelo"] = {"criterio": criterio}
    assert rodar_agente.justificativa_do_rastro(r) == "Escolhido. Critério: o mais recente: data decrescente, 1º"


@real
def test_arquivo_real_sem_restos_de_marcacao_na_justificativa():
    with open(PREDICOES, encoding="utf-8", newline="") as f:
        sujas = [r["Id_pedido"] for r in csv.DictReader(f) if rodar_agente.RESTO_DE_MARCACAO.search(r["Justificativa"])]
    assert sujas == []
