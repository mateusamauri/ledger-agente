from collections import defaultdict
from pathlib import Path

import pytest

from agente_comprovantes.tratamento.cadastro import Cadastro
from agente_comprovantes.tratamento.normalizacao import chave_nome

RAIZ = Path(__file__).resolve().parents[1]
PASTA_BASE = RAIZ / "data" / "base_candidato"


@pytest.fixture
def cadastro() -> Cadastro:
    """Cadastro mínimo, montado à mão."""
    cad = Cadastro(
        area_do_cc={"CC-MKT-01": "Marketing", "CC-TEC-01": "Tech", "CC-RH-02": "RH",
                    "CC-JUR-03": "Jurídico"},
        fornecedores={
            "99.300.553/0001-00": {"nome": "Lacerda & Pinheiro Manutenção EPP", "cc_padrao": "CC-TEC-01"},
            "99.301.506/0001-00": {"nome": "Litoral Comunicação S.A.", "cc_padrao": "CC-MKT-01"},
            "99.122.222/0001-00": {"nome": "Folha de pagamento - Colaboradores", "cc_padrao": "CC-RH-02"},
        },
        cnpjs_por_nome=defaultdict(set),
        solicitantes=[
            {"nome": "Camila Rocha", "email": "camila.rocha@empresa-ficticia.example",
             "area": "Marketing", "id_slack": "U001FICT01"},
            {"nome": "Renata Costa", "email": "renata.costa@empresa-ficticia.example",
             "area": "RH", "id_slack": "U012FICT12"},
        ],
    )
    for cnpj, f in cad.fornecedores.items():
        cad.cnpjs_por_nome[chave_nome(f["nome"])].add(cnpj)
    return cad
