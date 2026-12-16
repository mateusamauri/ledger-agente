"""Integração: lê a base real e confere o retrato DESTA base (ver docs/qualidade_dados.md).

Os números daqui não estão mais no código de produção: a atualização confere invariantes
(que valem para qualquer base) e o retrato desta base específica fica só neste teste.

Leva cerca de 1 minuto. É pulado se a base não estiver em data/base_candidato/.
Rodar só os rápidos: pytest -m "not integracao"
"""

import pytest

from agente_comprovantes.tratamento.base import construir_base
from agente_comprovantes.tratamento.relatorio import apurar

from .conftest import PASTA_BASE

pytestmark = [
    pytest.mark.integracao,
    pytest.mark.skipif(not (PASTA_BASE / "comprovantes").is_dir(), reason="base não encontrada"),
]


@pytest.fixture(scope="module")
def resultado():
    return construir_base(PASTA_BASE)


@pytest.fixture(scope="module")
def numeros(resultado):
    return apurar(resultado)


def test_retrato_149997_lidos_148156_pagamentos_141580_confiaveis(numeros):
    assert numeros["registros_lidos"] == 149_997
    assert numeros["pagamentos"] == 148_156
    assert numeros["confiaveis"] == 141_580


def test_500_pares_de_vias_e_demais_duplicatas(numeros):
    assert numeros["pares_de_vias"] == 500
    assert numeros["copias_outro_arquivo"] == 902
    assert numeros["copias_mesmo_arquivo"] == 439
    assert numeros["protocolos_duplicados"] == 1_841


def test_segunda_via_prevalece(resultado):
    pares = [p for p in resultado.pagamentos if p["tipo_duplicata"] == "par_de_vias"]
    assert len(pares) == 500 and all(p["via"] == 2 for p in pares)


def test_48_rodapes_encontrados(numeros):
    assert numeros["rodapes"] == 48


def test_os_48_rodapes_batem(numeros):
    assert numeros["rodapes_batendo"] == 48


def test_extrato_202606_26_tem_7_registros_sem_valor(resultado):
    (rodape,) = [r for r in resultado.rodapes if r["arquivo"] == "extrato_202606_26.txt"]
    assert rodape["sem_valor"] == 7


def test_metas_de_leitura(numeros):
    assert numeros["sem_protocolo"] == 950
    assert numeros["xml_registros_perdidos"] == 3
    assert numeros["xml_amp_sem_escape"] == 422
    assert numeros["xml_tags_sem_fechamento"] == 6
    assert numeros["linhas_vazias_txt"] == 98
    assert numeros["linhas_txt_separador_duplicado"] == 68
    assert numeros["linhas_fixas_truncadas"] == 64
    assert abs(numeros["linhas_txt_separador_faltando"] - 92) <= 2  # "cerca de 92"


def test_metas_de_conteudo(numeros):
    assert numeros["pagamentos_fora_cadastro"] == 1_265
    assert numeros["registros_folha"] == 4
    assert numeros["grafias_forma"] == 12
    assert abs(numeros["valor_suspeito_x100"] - 100) <= 5  # "cerca de 100"
    assert numeros["cc_vazio"] == 1_605
    assert numeros["conflitos_entre_copias"] == 0  # nesta base as cópias da mesma via concordam


def test_147206_protocolos_unicos(numeros):
    assert numeros["protocolos_unicos"] == 147_206  # 149.997 - 950 sem protocolo - 1.841 em dobro


def test_nenhum_registro_nao_confiavel_tem_marca_impeditiva_escondida(resultado):
    from agente_comprovantes.tratamento.base import MARCAS_IMPEDITIVAS

    for p in resultado.pagamentos:
        assert p["confiavel"] == (not set(p["marcas"]) & MARCAS_IMPEDITIVAS)
