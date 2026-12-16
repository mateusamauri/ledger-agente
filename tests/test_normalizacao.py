from datetime import date, datetime

import pytest

from agente_comprovantes.tratamento.normalizacao import (
    chave_nome,
    cnpj_trocando_letra_o,
    corrigir_mojibake,
    normalizar_cc,
    normalizar_cnpj,
    normalizar_conta,
    normalizar_data,
    normalizar_forma,
    normalizar_protocolo,
    normalizar_valor,
    normalizar_via,
    ultimos_digitos_conta,
)

CCS = {"CC-MKT-01", "CC-MKT-03", "CC-JUR-03"}


@pytest.mark.parametrize("bruto, esperado", [
    ("07/01/2026", date(2026, 1, 7)),
    ("07/01/26", date(2026, 1, 7)),
    ("2026-01-07", date(2026, 1, 7)),
    ("07-jan-2026", date(2026, 1, 7)),
    ("20260107", date(2026, 1, 7)),
    (datetime(2026, 1, 7), date(2026, 1, 7)),
    (46029, date(2026, 1, 7)),  # serial do Excel
])
def test_data_formatos(bruto, esperado):
    assert normalizar_data(bruto) == (esperado, None)


@pytest.mark.parametrize("bruto", ["15/13/2026", "31/04/2026", "05-xxx-2026", "05/07/0202",
                                   "05/07/2062", "05/07/2610", "16/03/2016", "lixo"])
def test_data_impossivel_ou_fora_de_2026(bruto):
    assert normalizar_data(bruto) == (None, "data_invalida")


def test_data_ausente():
    assert normalizar_data(None) == (None, "data_ausente")
    assert normalizar_data("  ") == (None, "data_ausente")


@pytest.mark.parametrize("bruto, esperado", [
    ("R$ 3.704,57", 3704.57),
    ("10.418,55", 10418.55),
    ("993,31", 993.31),
    ("5941.69", 5941.69),
    ("R$ 1.320.817,00", 1320817.00),  # o x100 é decidido em base.py, com contexto
    (12004.41, 12004.41),
    (2015, 2015.0),
])
def test_valor_formatos(bruto, esperado):
    assert normalizar_valor(bruto) == (esperado, None)


def test_valor_em_centavos_do_layout_fixo():
    assert normalizar_valor("0000000816588", centavos=True) == (8165.88, None)
    assert normalizar_valor("-000000970335", centavos=True) == (-9703.35, "valor_negativo")


def test_valor_problemas():
    assert normalizar_valor(None) == (None, "valor_ausente")
    assert normalizar_valor("abc") == (None, "valor_invalido")
    assert normalizar_valor(0) == (0.0, "valor_zero")
    assert normalizar_valor("-1.234,50") == (-1234.5, "valor_negativo")


def test_protocolo():
    assert normalizar_protocolo("PAG-2026-002989") == ("PAG-2026-002989", None)
    assert normalizar_protocolo("PAG2026139293") == ("PAG-2026-139293", None)
    assert normalizar_protocolo(None) == (None, "sem_protocolo")
    assert normalizar_protocolo("PAG-") == (None, "protocolo_invalido")


def test_cnpj():
    assert normalizar_cnpj("99.300.553/0001-00") == ("99.300.553/0001-00", None)
    assert normalizar_cnpj("99300553000100") == ("99.300.553/0001-00", None)
    assert normalizar_cnpj("99.301.681/ 0001-00") == ("99.301.681/0001-00", None)
    assert normalizar_cnpj(None) == (None, "cnpj_ausente")
    assert normalizar_cnpj("99.3O1.746/0001-00") == (None, "cnpj_invalido")  # letra O
    assert normalizar_cnpj("99.30.553/0001-00") == (None, "cnpj_invalido")   # dígito faltando


def test_cnpj_candidato_trocando_letra_o():
    assert cnpj_trocando_letra_o("99.3O1.746/0001-00") == "99.301.746/0001-00"
    assert cnpj_trocando_letra_o("99.301.746/0001-00") is None


@pytest.mark.parametrize("bruto, esperado", [
    ("CC-MKT-01", "CC-MKT-01"), ("CCMKT01", "CC-MKT-01"), ("MKT-03", "CC-MKT-03"),
    ("cc-jur-03", "CC-JUR-03"),
])
def test_cc_padronizado(bruto, esperado):
    assert normalizar_cc(bruto, CCS)[:2] == (esperado, None)


def test_cc_correcao_registrada_so_quando_muda():
    assert normalizar_cc("CC-MKT-01", CCS)[2] is None
    assert "CCMKT01" in normalizar_cc("CCMKT01", CCS)[2]


def test_cc_problemas():
    assert normalizar_cc(None, CCS) == (None, "cc_ausente", None)
    assert normalizar_cc("CC-FIN-97", CCS) == (None, "cc_invalido", None)  # não existe


@pytest.mark.parametrize("bruto, esperado", [
    ("PIX", "PIX"), ("Pix", "PIX"), ("pix", "PIX"), ("Transferência PIX", "PIX"),
    ("TED", "TED"), ("ted", "TED"), ("Transf. TED", "TED"),
    ("BOLETO", "BOLETO"), ("Boleto", "BOLETO"), ("Bol.", "BOLETO"), ("boleto bancário", "BOLETO"),
    ("BOL", "BOLETO"),
])
def test_forma_12_grafias(bruto, esperado):
    assert normalizar_forma(bruto) == (esperado, None)


def test_via():
    assert normalizar_via("2ª via") == (2, None)
    assert normalizar_via("1") == (1, None)
    assert normalizar_via(None) == (1, "via_ausente")


def test_conta_e_codigo_de_barras():
    assert normalizar_conta("001/1706/12631-5") == ("001/1706/12631-5", None)
    assert normalizar_conta("BOL:4374716681") == (None, "4374716681")
    assert ultimos_digitos_conta("001/1706/12631-5") == "6315"


def test_chave_nome_ignora_acento_caixa_e_espacos():
    assert chave_nome("Âmbar  Produções Ltda") == chave_nome("AMBAR PRODUCOES LTDA")


def test_mojibake():
    assert corrigir_mojibake("ManutenÃ§Ã£o") == ("Manutenção", True)
    assert corrigir_mojibake("Âmbar Comunicação") == ("Âmbar Comunicação", False)
