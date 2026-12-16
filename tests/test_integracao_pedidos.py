"""Integração: os 8.000 pedidos reais. Rápido (poucos segundos); pulado sem a base."""

import sys

import pytest

from agente_comprovantes.agente.pedidos import ler_e_extrair
from agente_comprovantes.tratamento.cadastro import carregar_cadastro

from .conftest import PASTA_BASE, RAIZ

pytestmark = [
    pytest.mark.integracao,
    pytest.mark.skipif(not (PASTA_BASE / "pedidos").is_dir(), reason="base não encontrada"),
]


@pytest.fixture(scope="module")
def numeros():
    cad = carregar_cadastro(PASTA_BASE / "centros_de_custo.xlsx")
    sys.path.insert(0, str(RAIZ / "scripts"))
    from extrair_pedidos import apurar

    return apurar(ler_e_extrair(PASTA_BASE / "pedidos", cad))


def test_le_8000_pedidos_com_area_do_cadastro(numeros):
    assert numeros["pedidos"] == 8000
    assert numeros["solicitante_no_cadastro"] == 8000
    assert numeros["area_confere"] == 8000


def test_metas_da_analise_anterior(numeros):
    assert numeros["folha"] == 500
    assert numeros["data_iso"] == 551
    assert numeros["valor_aproximado"] == 500
    assert numeros["referencia_relativa"] == 100


def test_todo_pedido_tem_fornecedor_ou_e_folha(numeros):
    assert numeros["sem_fornecedor_nem_folha"] == 0
    assert numeros["fornecedor_citado"] == 7500
