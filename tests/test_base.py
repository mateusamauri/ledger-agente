"""Padronização, correção com evidência, dedupe e rodapés, com registros montados à mão."""

from collections import Counter

from agente_comprovantes.tratamento.base import conferir_rodapes, deduplicar, padronizar
from agente_comprovantes.tratamento.ingestao.comum import novo_registro, novo_rodape


def bruto(arquivo="a.txt", linha=1, formato="txt_pv", **campos):
    base = {"protocolo": "PAG-2026-000001", "data": "07/01/2026", "valor": "1.000,00",
            "favorecido": "Litoral Comunicação S.A.", "cnpj": "99.301.506/0001-00",
            "centro_custo": "CC-MKT-01", "forma": "pix", "conta_destino": "001/8932/33774-4", "via": "1"}
    base.update(campos)
    return novo_registro(arquivo, formato, linha, base)


def test_registro_limpo(cadastro):
    r = padronizar(bruto(), cadastro)
    assert r["marcas"] == [] and r["correcoes"] == []
    assert r["nome_cadastro"] == "Litoral Comunicação S.A." and r["cc_padrao_fornecedor"] == "CC-MKT-01"


def test_cnpj_corrigido_quando_nome_bate_exatamente(cadastro):
    contagem = Counter()
    r = padronizar(bruto(cnpj="99.30.506/0001-00", favorecido="LITORAL COMUNICACAO S.A."), cadastro, contagem)
    assert r["cnpj"] == "99.301.506/0001-00"
    assert "cnpj_invalido" not in r["marcas"]
    assert any("nome bate exatamente" in c for c in r["correcoes"])
    assert contagem["cnpj_pelo_nome_cnpj_invalido"] == 1


def test_cnpj_nao_corrigido_sem_evidencia(cadastro):
    r = padronizar(bruto(cnpj="99.30.506/0001-00", favorecido="Litoral Comunicacoes"), cadastro)
    assert r["cnpj"] is None
    assert "cnpj_invalido" in r["marcas"] and r["correcoes"] == []


def test_cnpj_com_letra_o_corrigido_se_existe_no_cadastro(cadastro):
    r = padronizar(bruto(cnpj="99.3O1.506/0001-00", favorecido="Nome com erro"), cadastro)
    assert r["cnpj"] == "99.301.506/0001-00"
    assert any("letra O" in c for c in r["correcoes"])


def test_fornecedor_fora_do_cadastro(cadastro):
    r = padronizar(bruto(cnpj="99.300.007/0001-00", favorecido="Ondas Ltda"), cadastro)
    assert "fornecedor_fora_cadastro" in r["marcas"] and r["nome_cadastro"] is None


def test_valor_x100_marcado_fora_da_folha(cadastro):
    assert "valor_suspeito_x100" in padronizar(bruto(valor="1.320.817,00"), cadastro)["marcas"]
    folha = bruto(valor="1.450.000,00", cnpj="99.122.222/0001-00", centro_custo="CC-RH-02",
                  favorecido="Folha de pagamento - Colaboradores")
    assert "valor_suspeito_x100" not in padronizar(folha, cadastro)["marcas"]


def test_cc_sem_hifen_padronizado_e_inexistente_marcado(cadastro):
    r = padronizar(bruto(centro_custo="CCMKT01"), cadastro)
    assert r["cc"] == "CC-MKT-01" and r["correcoes"]
    r = padronizar(bruto(centro_custo="CC-FIN-97"), cadastro)
    assert r["cc"] is None and "cc_invalido" in r["marcas"]


def test_par_de_vias_prevalece_a_segunda_e_aponta_o_arquivo_dela(cadastro):
    primeira = padronizar(bruto(arquivo="lote_a.xml", via="1"), cadastro)
    segunda = padronizar(bruto(arquivo="lote_b.xml", via="2", centro_custo=None), cadastro)
    duplicatas = Counter()
    (pag,) = deduplicar([primeira, segunda], Counter(), duplicatas)

    assert pag["arquivo"] == "lote_b.xml" and pag["via"] == 2
    assert pag["tipo_duplicata"] == "par_de_vias" and duplicatas["par_de_vias"] == 1
    assert pag["copias"] == ["lote_a.xml:1"]
    # CC ausente na 2ª via, preenchido com evidência da 1ª via
    assert pag["cc"] == "CC-MKT-01" and "cc_ausente" not in pag["marcas"]
    assert any("cópia lote_a.xml:1" in c for c in pag["correcoes"])


def test_erro_x100_corrigido_pela_outra_copia(cadastro):
    errado = padronizar(bruto(arquivo="b.xlsx", linha=9, valor="1.320.817,00", via="2"), cadastro)
    certo = padronizar(bruto(arquivo="a.txt", valor="13.208,17"), cadastro)
    (pag,) = deduplicar([certo, errado], Counter(), Counter())
    assert pag["arquivo"] == "b.xlsx"
    assert pag["valor"] == 13208.17 and "valor_suspeito_x100" not in pag["marcas"]
    assert "conflito_entre_copias" not in pag["marcas"]


def test_copias_da_mesma_via_que_discordam_sao_conflito(cadastro):
    a = padronizar(bruto(arquivo="a.txt", valor="1.000,00"), cadastro)
    b = padronizar(bruto(arquivo="b.txt", valor="2.000,00"), cadastro)
    (pag,) = deduplicar([a, b], Counter(), duplicatas := Counter())
    assert duplicatas["copia_outro_arquivo"] == 1
    assert "conflito_entre_copias" in pag["marcas"]
    # as duas origens ficam registradas
    assert pag["observacoes"] == ["valor diverge entre a.txt:1 e b.txt:1: 1000.0 x 2000.0"]


def test_primeira_via_diferente_da_segunda_nao_e_conflito(cadastro):
    primeira = padronizar(bruto(arquivo="a.txt", valor="1.000,00", via="1"), cadastro)
    segunda = padronizar(bruto(arquivo="b.txt", valor="1.100,00", via="2"), cadastro)
    (pag,) = deduplicar([primeira, segunda], Counter(), Counter())
    assert pag["valor"] == 1100.0 and pag["arquivo"] == "b.txt"
    assert "conflito_entre_copias" not in pag["marcas"]
    assert "vale a 2ª via" in pag["observacoes"][0]


def test_sem_protocolo_nao_e_agrupado(cadastro):
    a = padronizar(bruto(protocolo=None), cadastro)
    b = padronizar(bruto(protocolo=None, linha=2), cadastro)
    assert len(deduplicar([a, b], Counter(), Counter())) == 2


def test_rodape_confere_qtd_e_soma(cadastro):
    regs = [padronizar(bruto(valor="100,00"), cadastro), padronizar(bruto(valor=None, linha=2), cadastro)]
    ok, errado = conferir_rodapes(regs, [novo_rodape("a.txt", 3, 2, 100.0), novo_rodape("a.txt", 3, 2, 150.0)])
    assert ok["bate"] and ok["sem_valor"] == 1
    assert not errado["bate"] and errado["diferenca_soma"] == 50.0
