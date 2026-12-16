"""Carga incremental, quarentena, invariantes, versão e troca da base sem reiniciar.

Tudo com arquivos SINTÉTICOS montados aqui (nunca arquivos da base do case).
"""

import json
import os
import shutil
import sys
import time

import openpyxl
import pyarrow.parquet as pq
import pytest

from agente_comprovantes.agente.ferramentas import Ferramentas
from agente_comprovantes.agente.pedidos import extrair
from agente_comprovantes.agente.politica import decidir_por_regras
from agente_comprovantes.tratamento import atualizacao
from agente_comprovantes.tratamento.atualizacao import atualizar, verificar_invariantes
from agente_comprovantes.tratamento.base import montar_base
from agente_comprovantes.tratamento.cadastro import carregar_cadastro
from agente_comprovantes.tratamento.ingestao import LEITORES

from .conftest import RAIZ

LITORAL = "99.301.506/0001-00"
PAMPA = "99.300.700/0001-00"
CABECALHO = "protocolo;data;valor;favorecido;cnpj;centro_custo;forma;conta_destino;via"


def linha(n, data="2026-05-07", valor="1.000,00", cnpj=LITORAL, cc="CC-MKT-01", via=1, nome=None):
    nome = nome or ("Litoral Comunicação S.A." if cnpj == LITORAL else "Pampa Engenharia ME")
    return f"PAG-2026-{n:06d};{data};R$ {valor};{nome};{cnpj};{cc};PIX;001/1706/12631-5;{via}"


def txt(pasta, nome, linhas):
    caminho = pasta / nome
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text("\n".join([CABECALHO, *linhas]) + "\n", encoding="utf-8")
    return caminho


def cadastro_xlsx(caminho, dono_mkt="Marketing", area_aline="Tech"):
    livro = openpyxl.Workbook()
    ccs = livro.active
    ccs.title = "centros_de_custo"
    ccs.append(["codigo", "descricao", "area_dona", "restrito"])
    for codigo, area in (("CC-MKT-01", dono_mkt), ("CC-TEC-01", "Tech"), ("CC-RH-02", "RH")):
        ccs.append([codigo, codigo, area, "não"])
    forn = livro.create_sheet("fornecedores")
    forn.append(["razao_social", "cnpj", "centro_custo_padrao"])
    forn.append(["Litoral Comunicação S.A.", LITORAL, "CC-MKT-01"])
    forn.append(["Pampa Engenharia ME", PAMPA, "CC-TEC-01"])
    sol = livro.create_sheet("solicitantes")
    sol.append(["nome", "email", "area", "id_slack"])
    sol.append(["Camila Rocha", "camila@x.example", "Marketing", "U1"])
    sol.append(["Aline Barros", "aline@x.example", area_aline, "U2"])
    livro.save(caminho)
    return caminho


@pytest.fixture
def ambiente(tmp_path):
    entrada = tmp_path / "entrada"
    entrada.mkdir()
    return entrada, cadastro_xlsx(tmp_path / "cadastro.xlsx"), tmp_path / "processado"


def tabela(saida, nome="pagamentos.parquet"):
    return pq.read_table(saida / nome)


def lotes():
    """Quatro arquivos com sobreposição: cópia idêntica, 1ª/2ª via em arquivos diferentes, sem protocolo."""
    return {
        "txt/a.txt": [linha(1), linha(2, valor="2.000,00"), linha(3, cnpj=PAMPA, cc="CC-TEC-01")],
        "txt/b.txt": [linha(2, valor="2.000,00"), linha(4, data="2026-06-01")],  # 2 = cópia idêntica
        "c.txt": [linha(3, cnpj=PAMPA, cc="CC-TEC-01", via=2), linha(5, data="2026-06-10")],  # 3 = 2ª via
        "zz/d.txt": [linha(6, data="2026-07-01"), "SEM;2026-07-02;R$ 10,00;Litoral Comunicação S.A.;"
                     f"{LITORAL};CC-MKT-01;PIX;001/1706/12631-5;1"],
    }


# ================================================================ incremental = completo


def test_incremental_da_exatamente_o_mesmo_que_completo(tmp_path):
    cad = cadastro_xlsx(tmp_path / "cadastro.xlsx")
    arquivos = lotes()
    nomes = list(arquivos)

    aos_poucos, saida_inc = tmp_path / "inc", tmp_path / "proc_inc"
    for nome in nomes[:2]:
        txt(aos_poucos, nome, arquivos[nome])
    assert atualizar(aos_poucos, cad, saida_inc).situacao == "publicada"
    for nome in nomes[2:]:
        txt(aos_poucos, nome, arquivos[nome])
    r_inc = atualizar(aos_poucos, cad, saida_inc)
    assert r_inc.lidos_agora == 2 and r_inc.reaproveitados == 2  # só os novos foram lidos

    de_uma_vez, saida_tudo = tmp_path / "tudo", tmp_path / "proc_tudo"
    for nome in nomes:
        txt(de_uma_vez, nome, arquivos[nome])
    r_tudo = atualizar(de_uma_vez, cad, saida_tudo)

    for parquet in ("pagamentos.parquet", "registros.parquet"):
        assert tabela(saida_inc, parquet).equals(tabela(saida_tudo, parquet)), parquet
    assert r_inc.versao["versao_base"] == r_tudo.versao["versao_base"]
    assert r_tudo.versao["contagens"]["pagamentos"] == 7  # 6 protocolos + 1 sem protocolo


def test_rodar_duas_vezes_sem_mudanca_nao_rele_nada(ambiente):
    entrada, cad, saida = ambiente
    for nome, linhas in lotes().items():
        txt(entrada, nome, linhas)
    primeira = atualizar(entrada, cad, saida)
    antes = (saida / "pagamentos.parquet").read_bytes()
    segunda = atualizar(entrada, cad, saida)
    assert segunda.situacao == "sem_mudanca" and segunda.codigo == 0
    assert segunda.lidos_agora == 0 and segunda.reaproveitados == 4
    assert (saida / "pagamentos.parquet").read_bytes() == antes
    assert json.loads((saida / "versao.json").read_text(encoding="utf-8")) == primeira.versao


def test_do_zero_rele_tudo_e_da_o_mesmo(ambiente):
    entrada, cad, saida = ambiente
    for nome, linhas in lotes().items():
        txt(entrada, nome, linhas)
    atualizar(entrada, cad, saida)
    antes = tabela(saida)
    r = atualizar(entrada, cad, saida, do_zero=True)
    assert r.situacao == "publicada" and r.lidos_agora == 4
    assert tabela(saida).equals(antes)


def test_cache_preserva_datas_do_excel(tmp_path):
    """O cache guarda os registros brutos; datas do Excel precisam voltar como datas."""
    livro = openpyxl.Workbook()
    aba = livro.active
    aba.title = "Mai-26"
    aba.append(["Protocolo", "Data", "Valor", "Favorecido", "CNPJ", "Centro de custo", "Forma", "Conta", "Via"])
    from datetime import datetime

    aba.append(["PAG-2026-000009", datetime(2026, 5, 7), 1234.5, "Litoral Comunicação S.A.", LITORAL,
                "CC-MKT-01", "PIX", "001/1706/12631-5", 1])
    caminho = tmp_path / "planilha.xlsx"
    livro.save(caminho)
    leitura = LEITORES[".xlsx"](caminho)
    atualizacao.gravar_cache(tmp_path / "c.parquet", leitura)
    de_volta = atualizacao.carregar_cache(tmp_path / "c.parquet", "planilha.xlsx")
    assert de_volta.registros == leitura.registros and de_volta.rodapes == leitura.rodapes


# ================================================================ vias, cópias e conflitos


def test_segunda_via_em_arquivo_novo_substitui_a_primeira(ambiente):
    entrada, cad, saida = ambiente
    txt(entrada, "antigo.txt", [linha(1, valor="1.000,00")])
    atualizar(entrada, cad, saida)
    txt(entrada, "novo.txt", [linha(1, valor="1.050,00", via=2)])
    atualizar(entrada, cad, saida)
    (pag,) = tabela(saida).to_pylist()
    assert (pag["arquivo"], pag["via"], pag["valor"]) == ("novo.txt", 2, 1050.0)
    assert pag["confiavel"] and "conflito_entre_copias" not in pag["marcas"]


def test_arquivo_repetido_com_outro_nome_nao_duplica(ambiente):
    entrada, cad, saida = ambiente
    original = txt(entrada, "lote.txt", [linha(1), linha(2)])
    atualizar(entrada, cad, saida)
    shutil.copy(original, entrada / "lote (cópia).txt")
    r = atualizar(entrada, cad, saida)
    assert r.versao["contagens"]["pagamentos"] == 2 and r.versao["contagens"]["registros"] == 2
    manifesto = {m["caminho"]: m for m in tabela(saida, "manifesto.parquet").to_pylist()}
    # o canônico é o primeiro na ordem dos caminhos ("lote (" vem antes de "lote."); o outro é duplicado
    assert manifesto["lote (cópia).txt"]["situacao"] == "ok"
    assert manifesto["lote.txt"]["situacao"] == "duplicado"
    assert manifesto["lote.txt"]["duplicado_de"] == "lote (cópia).txt"


def test_copias_conflitantes_viram_conflito_e_a_politica_escala(ambiente):
    entrada, cad, saida = ambiente
    txt(entrada, "x.txt", [linha(7, valor="3.000,00")])
    txt(entrada, "y.txt", [linha(7, valor="3.300,00")])  # mesma via, valor diferente
    r = atualizar(entrada, cad, saida)
    (pag,) = tabela(saida).to_pylist()
    assert "conflito_entre_copias" in pag["marcas"] and pag["confiavel"] is False
    relatorio = (saida / "qualidade_dados.md").read_text(encoding="utf-8")
    assert "PAG-2026-000007 — origens: x.txt:2, y.txt:2" in relatorio
    assert r.codigo == 0

    ferr = Ferramentas(carregar_cadastro(cad), saida / "pagamentos.parquet",
                       [{"id_pedido": "P1", "email": "camila@x.example"}])
    texto = "Preciso do comprovante de R$ 3.000,00 para a Litoral Comunicação S.A., feito em 2026-05-07."
    pedido = {"id_pedido": "P1", **extrair(texto)}
    pedido["valor_exato"] = None  # as duas cópias discordam no valor; busca só por data
    d = decidir_por_regras(pedido, ferr)
    assert d["acao"] == "escalar" and "não confiável" in d["justificativa"]


# ================================================================ quarentena


def test_layout_desconhecido_vai_para_quarentena_e_o_resto_e_publicado(ambiente):
    entrada, cad, saida = ambiente
    txt(entrada, "bom.txt", [linha(1)])
    (entrada / "extrato.pdf").write_bytes(b"%PDF-1.4 qualquer coisa")
    (entrada / "estranho.txt").write_text("isto não é\num layout conhecido\n", encoding="utf-8")
    (entrada / "vazio.xml").write_text("<?xml version='1.0'?><nada/>", encoding="utf-8")
    (entrada / "desktop.ini").write_text("[.ShellClassInfo]", encoding="utf-8")  # ignorado

    r = atualizar(entrada, cad, saida)
    assert r.codigo == 1 and r.situacao == "publicada"
    assert {m["caminho"] for m in r.quarentena_nova} == {"extrato.pdf", "estranho.txt", "vazio.xml"}
    assert r.versao["contagens"]["pagamentos"] == 1
    relatorio = (saida / "qualidade_dados.md").read_text(encoding="utf-8")
    assert "| extrato.pdf | quarentena | extensão não reconhecida (.pdf) |" in relatorio
    assert "desktop.ini" not in relatorio

    # a mesma quarentena não é "nova" na próxima execução
    assert atualizar(entrada, cad, saida).codigo == 0


def test_xml_cortado_no_meio_e_parcial_nao_quarentena(ambiente):
    entrada, cad, saida = ambiente
    bloco = ("<pagamento><protocolo>PAG-2026-000021</protocolo><dataPagamento>2026-05-07</dataPagamento>"
             "<valor>100.00</valor><tipo>PIX</tipo><favorecido><nome>Litoral Comunicação S.A.</nome>"
             f"<cnpj>{LITORAL}</cnpj></favorecido><centroCusto>CC-MKT-01</centroCusto></pagamento>")
    (entrada / "cortado.xml").write_text(
        f"<?xml version='1.0'?>\n<comprovantes>\n{bloco}\n<pagamento><protocolo>PAG-2026-0000", encoding="utf-8"
    )
    r = atualizar(entrada, cad, saida)
    (m,) = tabela(saida, "manifesto.parquet").to_pylist()
    assert m["situacao"] == "parcial" and "cortado" in m["motivo"]
    assert r.codigo == 0 and r.versao["contagens"]["pagamentos"] == 1


def test_arquivo_que_sumiu_sai_da_base_e_fica_no_relatorio(ambiente):
    entrada, cad, saida = ambiente
    txt(entrada, "fica.txt", [linha(1)])
    some = txt(entrada, "some.txt", [linha(2)])
    atualizar(entrada, cad, saida)
    some.unlink()
    r = atualizar(entrada, cad, saida)
    assert [m["caminho"] for m in r.removidos] == ["some.txt"]
    assert r.versao["contagens"]["pagamentos"] == 1
    assert "some.txt" in (saida / "qualidade_dados.md").read_text(encoding="utf-8")


# ================================================================ invariantes e troca atômica


def test_invariante_quebrada_nao_troca_a_base_anterior(ambiente, monkeypatch):
    entrada, cad, saida = ambiente
    txt(entrada, "a.txt", [linha(1)])
    atualizar(entrada, cad, saida)
    antes = {n: (saida / n).read_bytes() for n in (*atualizacao.SAIDAS, "versao.json")}

    txt(entrada, "b.txt", [linha(2)])
    falha = [{"nome": "nenhum registro some", "ok": False, "detalhe": "simulado"}]
    monkeypatch.setattr(atualizacao, "verificar_invariantes", lambda *a: falha)
    r = atualizar(entrada, cad, saida)

    assert (r.codigo, r.situacao) == (2, "bloqueada")
    assert {n: (saida / n).read_bytes() for n in antes} == antes  # nada trocado
    assert (saida / "_bloqueada" / "pagamentos.parquet").exists()  # a nova fica para inspeção


def _resultado(tmp_path):
    entrada = tmp_path / "e"
    for nome, linhas in lotes().items():
        txt(entrada, nome, linhas)
    manifesto, leituras, _ = atualizacao.ler_entrada(entrada, None, {}, do_zero=True)
    ordem = [(m["nome"], leituras[m["caminho"]]) for m in manifesto]
    cad = carregar_cadastro(cadastro_xlsx(tmp_path / "c.xlsx"))
    return montar_base(ordem, cad), manifesto, sum(len(lt.rodapes) for _, lt in ordem)


def test_invariantes_passam_numa_base_correta(tmp_path):
    assert all(i["ok"] for i in verificar_invariantes(*_resultado(tmp_path)))


def test_invariantes_pegam_registro_sumido_protocolo_repetido_e_envio_arriscado(tmp_path):
    r, manifesto, rodapes = _resultado(tmp_path)
    r.pagamentos.pop()  # um pagamento some
    r.pagamentos.append(dict(r.pagamentos[0]))  # um protocolo repete
    r.pagamentos[1] = {**r.pagamentos[1], "marcas": ["valor_negativo"], "confiavel": True}  # envio arriscado
    falhas = {i["nome"] for i in verificar_invariantes(r, manifesto, rodapes + 1) if not i["ok"]}
    assert falhas == {
        "nenhum registro some",
        "um protocolo aparece uma única vez em pagamentos",
        "rodapés conferidos e divergências listadas",
        "nenhum envio possível de pagamento não confiável",
    }


# ================================================================ versão, cadastro e troca sem reiniciar


def test_cadastro_novo_muda_a_versao_e_a_permissao(ambiente):
    entrada, cad, saida = ambiente
    txt(entrada, "a.txt", [linha(1)])  # CC-MKT-01
    v1 = atualizar(entrada, cad, saida).versao["versao_base"]
    ferr = Ferramentas(carregar_cadastro(cad), saida / "pagamentos.parquet",
                       [{"id_pedido": "P-ALINE", "email": "aline@x.example"}])
    (pag,) = ferr.buscar_pagamentos(LITORAL)
    assert ferr.consultar_solicitante("P-ALINE")["area"] == "Tech"
    assert ferr.checar_permissao("Tech", pag)["permitido"] is False

    cadastro_xlsx(cad, dono_mkt="Tech", area_aline="Marketing")  # cadastro atualizado
    v2 = atualizar(entrada, cad, saida).versao["versao_base"]
    assert v2 != v1

    assert ferr.conferir_versao() is True  # a mesma instância, sem reiniciar
    assert ferr.versao_base == v2
    assert ferr.consultar_solicitante("P-ALINE")["area"] == "Marketing"
    (pag,) = ferr.buscar_pagamentos(LITORAL)
    assert ferr.checar_permissao("Tech", pag)["permitido"] is True  # CC-MKT-01 agora é da Tech


def test_pagamento_novo_aparece_na_busca_sem_reiniciar(ambiente):
    entrada, cad, saida = ambiente
    txt(entrada, "a.txt", [linha(1)])
    atualizar(entrada, cad, saida)
    ferr = Ferramentas(carregar_cadastro(cad), saida / "pagamentos.parquet",
                       [{"id_pedido": "P1", "email": "camila@x.example"}])
    assert len(ferr.buscar_pagamentos(LITORAL)) == 1

    txt(entrada, "chegou_agora.txt", [linha(99, data="2026-11-30", valor="777,00")])
    atualizar(entrada, cad, saida)
    texto = "Preciso do comprovante de R$ 777,00 para a Litoral Comunicação S.A., feito em 2026-11-30."
    d = decidir_por_regras({"id_pedido": "P1", **extrair(texto)}, ferr)  # confere a versão sozinho
    assert d["acao"] == "enviar" and d["protocolo"] == "PAG-2026-000099"
    assert ferr.info_base["pagamentos_ate"] == "2026-11-30"

    v = ferr.versao_base
    assert atualizar(entrada, cad, saida).situacao == "sem_mudanca"
    assert ferr.conferir_versao() is False and ferr.versao_base == v


def test_busca_vazia_perto_do_fim_da_base_avisa_que_pode_nao_ter_chegado(ambiente):
    entrada, cad, saida = ambiente
    txt(entrada, "a.txt", [linha(1, data="2026-10-31")])
    atualizar(entrada, cad, saida)
    ferr = Ferramentas(carregar_cadastro(cad), saida / "pagamentos.parquet",
                       [{"id_pedido": "P1", "email": "camila@x.example"}])
    recente = "Preciso do comprovante de R$ 500,00 para a Litoral Comunicação S.A., feito em 2026-11-02."
    d = decidir_por_regras({"id_pedido": "P1", **extrair(recente)}, ferr)
    assert d["acao"] == "escalar"
    assert "pode ainda não ter chegado" in d["resposta_rascunho"] and "31/10/2026" in d["resposta_rascunho"]
    antigo = "Preciso do comprovante de R$ 500,00 para a Litoral Comunicação S.A., feito em 2026-03-02."
    d = decidir_por_regras({"id_pedido": "P1", **extrair(antigo)}, ferr)
    assert d["acao"] == "escalar" and "pode ainda não ter chegado" not in d["resposta_rascunho"]


# ================================================================ o comando (trava, códigos de saída)


@pytest.fixture
def comando():
    sys.path.insert(0, str(RAIZ / "scripts"))
    import atualizar_base

    return atualizar_base


def test_comando_codigos_de_saida_e_trava(ambiente, comando, monkeypatch):
    entrada, cad, saida = ambiente
    txt(entrada, "a.txt", [linha(1)])
    argv = [str(entrada), "--cadastro", str(cad), "--saida", str(saida)]
    assert comando.main(argv) == 0
    assert (saida / "logs" / "atualizar.log").read_text(encoding="utf-8").count("base publicada") == 1

    trava = saida / ".atualizar.trava"
    trava.write_text("outra execução")
    assert comando.main(argv) == 1  # outra atualização em andamento: não faz nada
    velho = time.time() - comando.TRAVA_VENCIDA_S - 60
    os.utime(trava, (velho, velho))
    assert comando.main(argv) == 0  # trava vencida é retomada
    assert not trava.exists()

    (entrada / "x.pdf").write_bytes(b"pdf")
    assert comando.main(argv) == 1  # quarentena nova

    monkeypatch.setattr(atualizacao, "verificar_invariantes",
                        lambda *a: [{"nome": "simulado", "ok": False, "detalhe": "x"}])
    txt(entrada, "b.txt", [linha(2)])
    assert comando.main(argv) == 2  # bloqueada


def test_entrada_vem_da_variavel_de_ambiente(ambiente, comando, monkeypatch):
    entrada, cad, saida = ambiente
    txt(entrada, "a.txt", [linha(1)])
    monkeypatch.setenv("ENTRADA_PAGAMENTOS", str(entrada))
    monkeypatch.setenv("CADASTRO", str(cad))
    monkeypatch.setenv("PASTA_PROCESSADO", str(saida))
    importlib_reload = __import__("importlib").reload
    modulo = importlib_reload(comando)  # os padrões do argparse leem o ambiente
    assert modulo.main([]) == 0
    assert (saida / "versao.json").exists()
    assert (entrada / "a.txt").exists()  # nada é movido nem apagado


def test_relatorio_traz_a_tabela_de_defeitos_com_tratamento_e_destino(ambiente):
    """O enunciado pede, para cada defeito: o tratamento e se foi sinalizado ou descartado."""
    entrada, cad, saida = ambiente
    txt(entrada, "bom.txt", [linha(1), "", linha(2)])
    atualizar(entrada, cad, saida)
    relatorio = (saida / "qualidade_dados.md").read_text(encoding="utf-8")
    assert "### Defeitos, tratamento e destino" in relatorio
    assert "| Defeito | Ocorrências | Tratamento | Destino |" in relatorio
    assert "| TXT com linha vazia | 1 linhas | ignorada | descartado (não é dado) |" in relatorio
    assert "sinalizado (`sem_protocolo`); não confiável, nunca é enviado" in relatorio


def test_relatorio_comeca_com_resumo_calculado_da_base(ambiente):
    """O resumo do topo é escrito pelo gerador: não some quando a base é montada de novo."""
    entrada, cad, saida = ambiente
    txt(entrada, "bom.txt", [linha(1), linha(2)])
    atualizar(entrada, cad, saida)
    relatorio = (saida / "qualidade_dados.md").read_text(encoding="utf-8")
    topo = relatorio.split("## Parte 1")[0]
    assert "**Resumo:**" in topo
    assert "1 arquivos lidos (1 inteiros) dão 2 registros" in topo
    assert sum(1 for x in topo.splitlines() if x.startswith("- ")) == 4
