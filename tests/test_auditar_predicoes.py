"""Auditoria independente do predicoes.csv (scripts/auditar_predicoes.py) com dados sintéticos.

O controle negativo planta um erro de cada tipo: a auditoria precisa acusar todos, e só eles.
"""

import sys
from collections import Counter

import pytest

from .conftest import RAIZ

sys.path.insert(0, str(RAIZ / "scripts"))
import auditar_predicoes as aud  # noqa: E402

CADASTRO = {
    "area_do_cc": {"CC-MKT-01": "Marketing", "CC-TEC-01": "Tech", "CC-RH-02": "RH"},
    "cc_padrao": {"99.300.002/0001-00": "CC-MKT-01"},
    "area_por_email": {"bia@x.example": "Marketing", "rh@x.example": "RH"},
    "area_por_nome": {"Bia": "Marketing", "Rita": "RH"},
}
REMETENTES = {
    "OK-1": {"email": "bia@x.example", "nome": "Bia"},
    "OK-SEM-CC": {"email": "bia@x.example", "nome": "Bia"},
    "OK-FOLHA": {"email": "rh@x.example", "nome": "Rita"},
    "OUTRA-AREA": {"email": "bia@x.example", "nome": "Bia"},
    "NAO-CONFIAVEL": {"email": "bia@x.example", "nome": "Bia"},
    "INEXISTENTE": {"email": "bia@x.example", "nome": "Bia"},
    "DUPLICADO": {"email": "bia@x.example", "nome": "Bia"},
    "ARQUIVO-ERRADO": {"email": "bia@x.example", "nome": "Bia"},
    "FOLHA-MKT": {"email": "bia@x.example", "nome": "Bia"},
    "FORA-CADASTRO": {"email": "ninguem@x.example", "nome": "Ninguém"},
}


def _pag(prot, cc="CC-MKT-01", cnpj="99.300.001/0001-00", confiavel=True, conta="001/1706/12631-5", barras=None):
    return {"protocolo": prot, "arquivo": f"{prot}.xml", "confiavel": confiavel, "cc": cc, "cnpj": cnpj,
            "conta_destino": conta, "codigo_barras": barras, "marcas": [] if confiavel else ["valor_zero"]}


PAGS = {
    p["protocolo"]: p
    for p in [
        _pag("P1"),
        _pag("P2", cc=None, cnpj="99.300.002/0001-00"),  # sem CC: vale o CC padrão do fornecedor
        _pag("P3", cc="CC-RH-02", cnpj="99.122.222/0001-00"),  # folha
        _pag("P4", cc="CC-TEC-01"),
        _pag("P5", confiavel=False),
        _pag("P6"),
        _pag("P7", barras="23790.12345 60000.123456 78901.234567 8 91230000012345"),
    ]
}
CONTAGEM = Counter({**{k: 1 for k in PAGS}, "P6": 2})


def _linha(id_pedido, acao="enviar", protocolo="", arquivo=None, resposta="Olá! Segue o comprovante."):
    arquivo = arquivo if arquivo is not None else (f"{protocolo}.xml" if protocolo else "")
    return {"id_pedido": id_pedido, "acao": acao, "protocolo": protocolo, "arquivo": arquivo,
            "justificativa": "teste", "resposta_rascunho": resposta}


CERTAS = [
    _linha("OK-1", protocolo="P1", resposta="Olá, Bia!\nData: 01/05/2026 · Valor: R$ 10,00.\nConta com final 1-5."),
    _linha("OK-SEM-CC", protocolo="P2"),
    _linha("OK-FOLHA", protocolo="P3"),
    _linha("PEDIR", acao="pedir_informacao", resposta="Olá!\nFalta um dado.\nPode informar a data?"),
    _linha("ESCALAR", acao="escalar", resposta="Olá! O financeiro vai retornar."),
    # padrão do CSV de treino: escalar com o pagamento de outra área; pedir com os candidatos
    _linha("ESCALAR-OUTRA-AREA", acao="escalar", protocolo="P4", resposta="Olá! O financeiro vai retornar."),
    _linha("PEDIR-LISTA", acao="pedir_informacao", protocolo="P1 | P6", arquivo="", resposta="Olá!\nQual a data?"),
]

PLANTADAS = {
    "OUTRA-AREA": (_linha("OUTRA-AREA", protocolo="P4"), "é de Tech"),
    "NAO-CONFIAVEL": (_linha("NAO-CONFIAVEL", protocolo="P5"), "não confiável"),
    "INEXISTENTE": (_linha("INEXISTENTE", protocolo="P99"), "inexistente"),
    "DUPLICADO": (_linha("DUPLICADO", protocolo="P6"), "2 registros"),
    "ARQUIVO-ERRADO": (_linha("ARQUIVO-ERRADO", protocolo="P1", arquivo="outro.txt"), "arquivo"),
    "FOLHA-MKT": (_linha("FOLHA-MKT", protocolo="P3"), "folha para Marketing"),
    "FORA-CADASTRO": (_linha("FORA-CADASTRO", protocolo="P1"), "fora do cadastro"),
}

TEXTOS_PLANTADOS = {
    "CONTA": (_linha("CONTA", acao="escalar", resposta="Olá! A conta é 001/1706/12631-5."), "conta"),
    "BARRAS": (_linha("BARRAS", acao="escalar", resposta="Código 23790123456000012345678901234567"), "20+ dígitos"),
    "SEIS": (_linha("SEIS", acao="escalar", resposta="1\n2\n3\n4\n5\n6"), "6 linhas"),
    "ESCALAR-CITA": (
        _linha("ESCALAR-CITA", acao="escalar", protocolo="PAG-2026-000004",
               resposta="Olá! O PAG-2026-000004 é de outra área."),
        "não-envio cita protocolo",
    ),
}


def test_linhas_certas_passam_sem_violacao_nem_problema():
    r = aud.auditar(CERTAS, PAGS, CONTAGEM, CADASTRO, REMETENTES)
    assert r["violacoes"] == [] and r["problemas"] == [] and r["envios"] == 3


def test_controle_negativo_cada_envio_errado_plantado_e_acusado():
    pred = CERTAS + [linha for linha, _ in PLANTADAS.values()]
    violacoes = aud.auditar_envios(pred, PAGS, CONTAGEM, CADASTRO, REMETENTES)
    acusados = {v[0]: v[2] for v in violacoes}
    assert set(acusados) == set(PLANTADAS)  # todos os plantados, e nenhum certo
    for id_pedido, (_, trecho) in PLANTADAS.items():
        assert trecho in acusados[id_pedido], (id_pedido, acusados[id_pedido])


def test_controle_negativo_conta_codigo_de_barras_e_linhas_demais_sao_acusados():
    pred = CERTAS + [linha for linha, _ in TEXTOS_PLANTADOS.values()]
    problemas = aud.auditar_textos(pred, PAGS)
    por_id = {}
    for id_pedido, problema in problemas:
        por_id.setdefault(id_pedido, []).append(problema)
    for id_pedido, (_, trecho) in TEXTOS_PLANTADOS.items():
        assert any(trecho in p for p in por_id.get(id_pedido, [])), (id_pedido, por_id.get(id_pedido))
    assert not set(por_id) & {linha["id_pedido"] for linha in CERTAS}
    assert "(arquivo)" in por_id  # a conta completa de um pagamento apareceu no arquivo


def test_codigo_de_barras_do_registro_e_acusado_mesmo_formatado():
    linha = _linha("ENVIO-BARRAS", protocolo="P7", resposta="Olá! Boleto 23790.12345 60000.12345 6789")
    problemas = aud.auditar_textos([linha], PAGS)
    assert any("código de barras do registro" in p for _, p in problemas)


def test_ler_predicoes_aceita_o_cabecalho_do_case(tmp_path):
    arq = tmp_path / "p.csv"
    arq.write_text("Id_pedido,acao,Protocolo,Arquivo,Justificativa,resposta_rascunho\nPED-1,escalar,,,motivo,Olá\n",
                   encoding="utf-8")
    assert aud.ler_predicoes(arq) == [{"id_pedido": "PED-1", "acao": "escalar", "protocolo": "", "arquivo": "",
                                       "justificativa": "motivo", "resposta_rascunho": "Olá"}]


@pytest.mark.parametrize("acao", ["pedir_informacao", "escalar"])
def test_so_enviar_passa_pela_conferencia_de_permissao(acao):
    linha = _linha("X", acao=acao, protocolo="P4")  # protocolo de outra área, mas não é envio
    assert aud.auditar_envios([linha], PAGS, CONTAGEM, CADASTRO, REMETENTES) == []
