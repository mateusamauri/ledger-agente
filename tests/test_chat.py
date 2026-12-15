"""Chat do Ledger, de ponta a ponta, sem chave de API e sem rede.

Usa a base sintética de demonstração (agente_comprovantes/demo.py), publicada pelo mesmo
`atualizar` da base real, e um modelo FALSO para o caminho com IA.
"""

import csv
import json
from datetime import date, datetime

import pytest

from agente_comprovantes import chat, demo
from agente_comprovantes.atualizacao import atualizar
from agente_comprovantes.llm import Chamada, Turno, Uso
from agente_comprovantes.llm.anthropic import custo
from agente_comprovantes.resposta import CONFERENCIA, rascunho_enviar

BIA = "bia.teixeira@demo.example"  # Marketing
BRISA, CUME = "99.901.001/0001-00", "99.901.002/0001-00"
AGORA = datetime(2026, 12, 14, 10, 0)


@pytest.fixture
def base(tmp_path):
    caminhos = demo.criar_base_demo(tmp_path / "demo")
    return caminhos, chat.abrir_ferramentas(caminhos["processado"])


@pytest.fixture
def regras():
    return chat.Motor(chat.REGRAS, "Regras (sem IA)", True)


class ModeloFalso:
    """Roteiro fixo de chamadas, um turno por item. Uma conversa nova a cada volta do chat."""

    modelo = "falso"

    def __init__(self, roteiro):
        self.roteiro = list(roteiro)
        self.textos_iniciais = []

    def nova_conversa(self, sistema, ferramentas, texto):
        self.textos_iniciais.append(texto)
        return self

    def responder(self):
        chamadas = self.roteiro.pop(0) if self.roteiro else []
        return Turno(
            chamadas=[Chamada(f"c{i}", n, a) for i, (n, a) in enumerate(chamadas)],
            parada="tool_use",
            uso=Uso(entrada=100, saida=20),
        )

    def devolver(self, resultados):
        pass

    def lembrar(self, texto):
        pass

    def custo(self, uso):
        return custo("claude-haiku-5-5", uso)


def ia():
    return chat.Motor(chat.CLAUDE, "Claude (falso)", True, modelo="falso")


def registrar_decisao(acao, protocolo="", resposta="Olá! Pode informar o valor exato do pagamento?", criterio=None):
    args = {"acao": acao, "protocolo": protocolo, "justificativa": "teste", "resposta": resposta}
    if criterio is not None:
        args["criterio"] = criterio
    return ("registrar_decisao", args)


# ---------------------------------------------------------------- motores


def test_sem_chave_o_padrao_e_regras_e_claude_fica_desabilitado():
    lista = chat.motores({}, checar_ollama=lambda host: (False, "fora do ar"))
    claude = next(m for m in lista if m.id == chat.CLAUDE)
    assert not claude.disponivel and "ANTHROPIC_API_KEY" in claude.aviso
    assert chat.motor_padrao(lista).id == chat.REGRAS


def test_com_chave_o_padrao_e_claude():
    lista = chat.motores({"ANTHROPIC_API_KEY": "x"}, checar_ollama=lambda host: (False, "fora do ar"))
    assert chat.motor_padrao(lista).id == chat.CLAUDE
    assert next(m for m in lista if m.id == chat.CLAUDE).modelo == "claude-haiku-5-5"


def test_ollama_fora_do_ar_vira_aviso_sem_excecao():
    ok, aviso = chat.ollama_no_ar("http://127.0.0.1:9", espera=0.5)  # porta sem serviço
    assert ok is False and aviso


# ---------------------------------------------------------------- as três ações, pelo motor de regras


def test_envio_com_cartao_sem_conta_completa(base, regras):
    _, ferr = base
    d = chat.atender(chat.Conversa(BIA), demo.PEDIDO_ENVIO, ferr, regras, agora=AGORA)
    assert d["acao"] == "enviar" and d["protocolo"] == "PAG-2026-900004"
    c = chat.cartao(d)
    assert c == {
        "protocolo": "PAG-2026-900004",
        "fornecedor": "Delta Eventos ME",
        "data": "25/11/2026",
        "valor": "R$ 7.650,00",
        "conta": "final 8876",
        "arquivo": "pagamentos_nov.txt",
    }
    tela = json.dumps([c, chat.passos(d["rastro"]), d["resposta_rascunho"]], ensure_ascii=False)
    assert "99887" not in tela  # a conta 237/3003/99887-6 nunca aparece inteira


def test_como_decidi_lista_as_ferramentas_em_ordem(base, regras):
    _, ferr = base
    d = chat.atender(chat.Conversa(BIA), demo.PEDIDO_ENVIO, ferr, regras, agora=AGORA)
    assert [p["ferramenta"] for p in chat.passos(d["rastro"])] == [
        "extrair_campos",
        "consultar_solicitante",
        "identificar_fornecedor",
        "buscar_pagamentos",
        "checar_permissao",
        "consultar_solicitante (trava final)",
    ]
    r = d["rastro"]
    assert r["motor"] == "regras" and r["custo_usd"] == 0.0 and r["segundos"] >= 0
    assert r["area"] == "Marketing" and r["decisao_final"]["trava_acionada"] is False


def test_pergunta_e_resposta_no_proprio_chat(base, regras):
    _, ferr = base
    conversa = chat.Conversa(BIA)
    d1 = chat.atender(conversa, demo.PEDIDO_AMBIGUO, ferr, regras, agora=AGORA)
    assert d1["acao"] == "pedir_informacao" and not conversa.encerrada
    assert "valor exato" in d1["resposta_rascunho"]
    d2 = chat.atender(conversa, demo.RESPOSTA_AMBIGUO, ferr, regras, agora=AGORA)
    assert d2["acao"] == "enviar" and d2["protocolo"] == "PAG-2026-900001" and not conversa.encerrada
    assert demo.PEDIDO_AMBIGUO in d2["rastro"]["texto"] and demo.RESPOSTA_AMBIGUO in d2["rastro"]["texto"]


def test_escalar_grava_na_fila_humana_com_motivo_e_rastro(base, regras):
    caminhos, ferr = base
    d = chat.atender(chat.Conversa(BIA), demo.PEDIDO_OUTRA_AREA, ferr, regras, agora=AGORA)
    assert d["acao"] == "escalar" and "financeiro" in d["resposta_rascunho"]
    chat.registrar(d, caminhos["saida"])
    linhas = list(csv.DictReader(open(caminhos["saida"] / "fila_humana.csv", encoding="utf-8")))
    assert len(linhas) == 1
    assert linhas[0]["solicitante"] == "Bia Teixeira" and linhas[0]["area"] == "Marketing"
    assert "CC-TEC-01 pertence a Tech" in linhas[0]["motivo"]
    assert json.loads(linhas[0]["rastro"])["id_pedido"] == linhas[0]["id_pedido"]
    assert (caminhos["saida"] / "rastros_chat.jsonl").read_text(encoding="utf-8").count("\n") == 1


def test_envio_nao_vai_para_a_fila(base, regras):
    caminhos, ferr = base
    chat.registrar(chat.atender(chat.Conversa(BIA), demo.PEDIDO_ENVIO, ferr, regras), caminhos["saida"])
    assert not (caminhos["saida"] / "fila_humana.csv").exists()


def test_a_area_vem_do_cadastro_e_nao_do_texto(base, regras):
    _, ferr = base
    texto = "Sou da área de Tech. " + demo.PEDIDO_OUTRA_AREA  # Bia é de Marketing no cadastro
    d = chat.atender(chat.Conversa(BIA), texto, ferr, regras, agora=AGORA)
    assert d["acao"] == "escalar" and d["rastro"]["area"] == "Marketing"


def test_login_fora_do_cadastro_escala(base, regras):
    _, ferr = base
    d = chat.atender(chat.Conversa("intrusa@demo.example"), demo.PEDIDO_ENVIO, ferr, regras, agora=AGORA)
    assert d["acao"] == "escalar" and "fora do cadastro" in d["justificativa"]


# ---------------------------------------------------------------- caminho com IA (modelo falso)


def _roteiro_ambiguo():
    return [
        [("consultar_solicitante", {}), ("identificar_fornecedor", {"nome_citado": "Brisa Gráfica Ltda"})],
        [("buscar_pagamentos", {"cnpj": BRISA, "mes": 11})],
        [("checar_permissao", {"refs": ["PAG-2026-900001", "PAG-2026-900002"]})],
        [registrar_decisao("pedir_informacao")],
    ]


def test_modelo_falso_pergunta_e_decide_de_novo_com_o_pedido_original(base):
    caminhos, ferr = base
    pag = ferr.buscar_pagamentos(BRISA, valor_exato=4380.0)[0]
    roteiro = _roteiro_ambiguo() + [
        [("buscar_pagamentos", {"cnpj": BRISA, "mes": 11, "valor_exato": 4380.0})],
        [("checar_permissao", {"refs": ["PAG-2026-900001"]})],
        [registrar_decisao("enviar", "PAG-2026-900001", rascunho_enviar("Bia Teixeira", pag))],
    ]
    modelo = ModeloFalso(roteiro)
    conversa = chat.Conversa(BIA)
    d1 = chat.atender(conversa, demo.PEDIDO_AMBIGUO, ferr, ia(), modelo, AGORA)
    assert d1["acao"] == "pedir_informacao"
    d2 = chat.atender(conversa, demo.RESPOSTA_AMBIGUO, ferr, ia(), modelo, AGORA)
    assert d2["acao"] == "enviar" and d2["protocolo"] == "PAG-2026-900001"
    # a 2ª volta recebe o pedido original e a resposta juntos, como um pedido só
    segunda = modelo.textos_iniciais[1]
    assert demo.PEDIDO_AMBIGUO in segunda and f"Complemento: {demo.RESPOSTA_AMBIGUO}" in segunda
    assert d2["rastro"]["motor"] == "claude" and d2["rastro"]["custo_usd"] > 0
    assert chat.passos(d2["rastro"])[-1]["ferramenta"] == "registrar_decisao"


def test_limite_de_tres_voltas_escala(base):
    caminhos, ferr = base
    modelo = ModeloFalso(_roteiro_ambiguo() * 3)
    conversa = chat.Conversa(BIA)
    acoes = []
    for texto in (demo.PEDIDO_AMBIGUO, "não lembro", "acho que foi em novembro"):
        d = chat.atender(conversa, texto, ferr, ia(), modelo, AGORA)
        chat.registrar(d, caminhos["saida"])
        acoes.append(d["acao"])
    assert acoes == ["pedir_informacao", "pedir_informacao", "escalar"]
    assert conversa.encerrada and conversa.voltas == chat.MAX_VOLTAS
    assert "Limite de 3 voltas" in d["justificativa"] and "financeiro" in d["resposta_rascunho"]
    fila = list(csv.DictReader(open(caminhos["saida"] / "fila_humana.csv", encoding="utf-8")))
    assert len(fila) == 1 and "Complemento: acho que foi em novembro" in fila[0]["texto"]
    with pytest.raises(RuntimeError):
        chat.atender(conversa, "mais uma", ferr, ia(), modelo, AGORA)


def test_trava_final_age_no_chat_quando_a_ia_tenta_enviar_de_outra_area(base):
    _, ferr = base
    roteiro = [
        [("identificar_fornecedor", {"nome_citado": "Cume Software S.A."})],
        [("buscar_pagamentos", {"cnpj": CUME, "data": "2026-11-10"})],
        [registrar_decisao("enviar", "PAG-2026-900003", "Olá, Bia! Segue o comprovante.")],
    ]
    d = chat.atender(chat.Conversa(BIA), demo.PEDIDO_OUTRA_AREA, ferr, ia(), ModeloFalso(roteiro), AGORA)
    assert d["acao"] == "escalar" and d["trava_acionada"] is True
    assert chat.cartao(d) is None and "sem permissão" in d["justificativa"]


# ---------------------------------------------------------------- segurança e base


def test_mensagem_vazia_ou_longa_demais_nao_vai_para_a_decisao(base, regras):
    _, ferr = base
    conversa = chat.Conversa(BIA)
    for texto in ("   ", "x" * (chat.MAX_CARACTERES + 1)):
        with pytest.raises(chat.MensagemInvalida):
            chat.atender(conversa, texto, ferr, regras)
    assert conversa.mensagens == [] and conversa.voltas == 0


def test_mascara_codigo_de_barras_mas_nao_protocolo_nem_cnpj():
    texto = (
        "boleto 23790.12345 67890.123456 78901.234567 8 90123456789012 do PAG-2026-900003, 99.901.002/0001-00"
    )
    saida = chat.mascarar(texto)
    assert "23790" not in saida and "PAG-2026-900003" in saida and "99.901.002/0001-00" in saida


def test_base_nova_com_o_chat_aberto_vale_na_proxima_pergunta(base, regras):
    caminhos, ferr = base
    assert "pagamentos até 28/11/2026" in chat.rodape(ferr.info_base)
    pedido = "Preciso do comprovante do pagamento de 14/12/2026 da Delta Eventos ME, no valor de R$ 321,00."
    assert chat.atender(chat.Conversa(BIA), pedido, ferr, regras)["acao"] == "escalar"

    linha = demo.linha_txt(
        "PAG-2026-990001",
        date(2026, 12, 14),
        321.0,
        "99.901.003/0001-00",
        "CC-MKT-01",
        "PIX",
        "341/5555/12345-6",
    )
    demo.gravar_txt(caminhos["entrada"] / "novo.txt", [linha])
    assert atualizar(caminhos["entrada"], caminhos["cadastro"], caminhos["processado"]).codigo == 0

    d = chat.atender(chat.Conversa(BIA), pedido, ferr, regras)  # mesmo objeto, sem reiniciar
    assert d["acao"] == "enviar" and d["protocolo"] == "PAG-2026-990001"
    assert "pagamentos até 14/12/2026" in chat.rodape(ferr.info_base)


# ---------------------------------------------------------------- sigilo: o texto não depende da busca


def test_ia_outra_area_e_inexistente_na_mesma_data_dao_o_mesmo_texto(base):
    """Pelo caminho da IA: o modelo escreve textos diferentes (um revela a outra área), mas o
    texto que chega à pessoa é o mesmo, porque o de escalar é sempre montado pelo código."""
    _, ferr = base
    outra_area = ModeloFalso(
        [
            [("identificar_fornecedor", {"nome_citado": "Cume Software S.A."})],
            [("buscar_pagamentos", {"cnpj": CUME, "data": "2026-11-10"})],
            [("checar_permissao", {"refs": ["PAG-2026-900003"]})],
            [registrar_decisao("escalar", resposta="Olá, Bia! Esse boleto é do CC-TEC-01, de Tech.")],
        ]
    )
    inexistente = ModeloFalso(
        [
            [("identificar_fornecedor", {"nome_citado": "Delta Eventos ME"})],
            [("buscar_pagamentos", {"cnpj": "99.901.003/0001-00", "data": "2026-11-10"})],
            [registrar_decisao("escalar", resposta="Olá, Bia! Não achei nenhum pagamento nessa data.")],
        ]
    )
    d1 = chat.atender(chat.Conversa(BIA), demo.PEDIDO_OUTRA_AREA, ferr, ia(), outra_area, AGORA)
    d2 = chat.atender(
        chat.Conversa(BIA),
        "Preciso do comprovante do boleto da Delta Eventos ME de 10/11/2026.",
        ferr,
        ia(),
        inexistente,
        AGORA,
    )
    assert d1["acao"] == d2["acao"] == "escalar"
    assert d1["resposta_rascunho"] == d2["resposta_rascunho"]
    assert "Tech" not in d1["resposta_rascunho"]


def test_limite_de_voltas_explica_o_motivo(base):
    _, ferr = base
    modelo = ModeloFalso(_roteiro_ambiguo() * 3)
    conversa = chat.Conversa(BIA)
    for texto in (demo.PEDIDO_AMBIGUO, "não lembro", "acho que foi em novembro"):
        d = chat.atender(conversa, texto, ferr, ia(), modelo, AGORA)
    assert "ao longo da nossa conversa" in d["resposta_rascunho"]


# ---------------------------------------------------------------- achados do teste manual (Henrique, Jurídico)

CAIO = "caio.nunes@demo.example"  # Tech


@pytest.mark.parametrize(
    "resposta, protocolo",
    [("foi em 03/11", "PAG-2026-900001"), ("o valor foi 4.380,00", "PAG-2026-900001")],
)
def test_resposta_ao_pedir_completa_o_pedido_sem_vazar_rotulo(base, regras, resposta, protocolo):
    """O rótulo "Complemento:" que junta as mensagens nunca chega ao extrator."""
    _, ferr = base
    conversa = chat.Conversa(BIA)
    assert chat.atender(conversa, demo.PEDIDO_AMBIGUO, ferr, regras, agora=AGORA)["acao"] == "pedir_informacao"
    d = chat.atender(conversa, resposta, ferr, regras, agora=AGORA)
    assert d["acao"] == "enviar" and d["protocolo"] == protocolo
    extracao = chat.passos(d["rastro"])[0]
    assert extracao["ferramenta"] == "extrair_campos" and "Complemento" not in extracao["resumo"]
    assert "fornecedor_citado=Brisa Gráfica Ltda," in extracao["resumo"]


def test_regras_nao_interpretam_criterio_de_escolha(base, regras):
    """A diferença entre regras e agente: "o mais recente" fica para a IA; as regras perguntam."""
    _, ferr = base
    conversa = chat.Conversa(BIA)
    chat.atender(conversa, demo.PEDIDO_AMBIGUO, ferr, regras, agora=AGORA)
    assert chat.atender(conversa, "o mais recente", ferr, regras, agora=AGORA)["acao"] == "pedir_informacao"


def test_correcao_depois_do_envio_na_mesma_conversa(base, regras):
    _, ferr = base
    conversa = chat.Conversa(BIA)
    chat.atender(conversa, demo.PEDIDO_AMBIGUO, ferr, regras, agora=AGORA)
    d1 = chat.atender(conversa, "foi o de R$ 4.380,00", ferr, regras, agora=AGORA)
    assert d1["protocolo"] == "PAG-2026-900001" and not conversa.encerrada
    d2 = chat.atender(conversa, "não, foi o de 1.215,40", ferr, regras, agora=AGORA)
    assert d2["acao"] == "enviar" and d2["protocolo"] == "PAG-2026-900002"  # o valor novo vale
    assert conversa.encerrada  # 3 decisões: limite da conversa


def test_modelo_falso_extrair_campos_le_so_o_texto_da_pessoa(base):
    _, ferr = base
    roteiro = _roteiro_ambiguo() + [
        [("extrair_campos", {})],
        [("buscar_pagamentos", {"cnpj": BRISA, "ordenar_por": "data", "sentido": "decrescente"})],
        [registrar_decisao("escalar")],
    ]
    modelo = ModeloFalso(roteiro)
    conversa = chat.Conversa(BIA)
    chat.atender(conversa, demo.PEDIDO_AMBIGUO, ferr, ia(), modelo, AGORA)
    d = chat.atender(conversa, "o mais recente", ferr, ia(), modelo, AGORA)
    chamadas = d["rastro"]["chamadas"]
    campos = next(c["resposta"] for c in chamadas if c["ferramenta"] == "extrair_campos")
    assert campos["fornecedor_citado"] == "Brisa Gráfica Ltda"
    busca = next(c["resposta"] for c in chamadas if c["ferramenta"] == "buscar_pagamentos")
    assert busca["total"] == 2
    assert [p["protocolo"] for p in busca["pagamentos"]] == ["PAG-2026-900002", "PAG-2026-900001"]


def _roteiro_criterio(ordenar_por, sentido, protocolo, criterio="critério do pedido"):
    return [
        [("consultar_solicitante", {}), ("identificar_fornecedor", {"nome_citado": "Brisa Gráfica Ltda"})],
        [("buscar_pagamentos", {"cnpj": BRISA, "ordenar_por": ordenar_por, "sentido": sentido})],
        [("checar_permissao", {"refs": [protocolo]})],
        [registrar_decisao("enviar", protocolo, "texto qualquer", criterio=criterio)],
    ]


@pytest.mark.parametrize(
    "palavra, ordenar_por, sentido, protocolo",
    [
        ("mais recente", "data", "decrescente", "PAG-2026-900002"),  # 18/11
        ("mais antigo", "data", "crescente", "PAG-2026-900001"),  # 03/11
        ("de maior valor", "valor", "decrescente", "PAG-2026-900001"),  # 4.380,00
        ("de menor valor", "valor", "crescente", "PAG-2026-900002"),  # 1.215,40
    ],
)
def test_modelo_falso_com_criterio_envia(base, palavra, ordenar_por, sentido, protocolo):
    _, ferr = base
    pag = next(p for p in ferr.buscar_pagamentos(BRISA) if p["protocolo"] == protocolo)
    texto = f"Me manda o comprovante do pagamento {palavra} da Brisa Gráfica Ltda?"
    roteiro = _roteiro_criterio(ordenar_por, sentido, protocolo, f"o {palavra}")
    d = chat.atender(chat.Conversa(BIA), texto, ferr, ia(), ModeloFalso(roteiro), AGORA)
    assert d["acao"] == "enviar" and d["protocolo"] == protocolo and d["trava_acionada"] is False
    assert d["resposta_rascunho"] == rascunho_enviar("Bia Teixeira", pag)
    assert f"Critério: o {palavra}" in d["justificativa"]


@pytest.mark.parametrize("motor", ["regras", "ia"])
@pytest.mark.parametrize(
    "texto, sentido, protocolo",
    [
        ("Preciso do último comprovante da Brisa Gráfica Ltda.", "decrescente", "PAG-2026-900002"),
        ("Preciso do primeiro comprovante da Brisa Gráfica Ltda.", "crescente", "PAG-2026-900001"),
    ],
)
def test_criterio_de_outra_area_escala_com_texto_neutro(base, regras, motor, texto, sentido, protocolo):
    _, ferr = base
    if motor == "regras":
        d = chat.atender(chat.Conversa(CAIO), texto, ferr, regras, agora=AGORA)
    else:
        roteiro = _roteiro_criterio("data", sentido, protocolo)
        d = chat.atender(chat.Conversa(CAIO), texto, ferr, ia(), ModeloFalso(roteiro), AGORA)
    assert d["acao"] == "escalar" and chat.cartao(d) is None
    assert CONFERENCIA in d["resposta_rascunho"] and "Brisa" not in d["resposta_rascunho"]
