"""Laço do agente com um modelo FALSO (roteiro fixo de chamadas), sem rede e sem custo.

Testa o que é código nosso: execução das ferramentas, limite de turnos, falhas, a trava final
valendo para a IA, e o formato das requisições ao SDK da Anthropic.
"""

import json
from datetime import date, datetime
from types import SimpleNamespace

import pytest

from agente_comprovantes.agente.agente import FERRAMENTAS, SISTEMA, decidir_com_agente
from agente_comprovantes.agente.llm import Chamada, FalhaDoModelo, Turno, Uso
from agente_comprovantes.agente.llm.anthropic import ClienteAnthropic, custo
from agente_comprovantes.agente.resposta import rascunho_enviar, rascunho_pedir_informacao

from .test_ferramentas_politica import LITORAL, PAMPA, ferr  # noqa: F401  (fixture)


class ModeloFalso:
    """Devolve, a cada turno, as chamadas do roteiro. Guarda os resultados recebidos."""

    modelo = "falso"

    def __init__(self, roteiro, erro_no_turno=None):
        self.roteiro = list(roteiro)
        self.erro_no_turno = erro_no_turno
        self.resultados = []
        self.lembretes = []

    def nova_conversa(self, sistema, ferramentas, texto):
        self.texto_inicial = texto
        return self

    def responder(self):
        n = len(self.resultados) + len(self.lembretes) + 1
        if self.erro_no_turno == n:
            raise FalhaDoModelo("API 529: overloaded")
        chamadas = self.roteiro.pop(0) if self.roteiro else []
        return Turno(
            chamadas=[Chamada(f"c{n}{i}", nome, args) for i, (nome, args) in enumerate(chamadas)],
            parada="tool_use" if chamadas else "end_turn",
            uso=Uso(entrada=100, saida=20, cache_leitura=1000),
        )

    def devolver(self, resultados):
        self.resultados.append(resultados)

    def lembrar(self, texto):
        self.lembretes.append(texto)

    def custo(self, uso):
        return custo("claude-haiku-5-5", uso)


def pedido(id_pedido="PED-MKT", texto="Preciso do comprovante do pagamento de 07/05/2026 da Litoral Comunicação S.A."):
    return {"id_pedido": id_pedido, "canal": "csv", "data_hora": datetime(2026, 11, 10, 9, 0),
            "solicitante": "Camila Rocha", "texto": texto}


RESPOSTA_OK = (
    "Olá, Camila! Segue o comprovante do pagamento a Litoral Comunicação S.A.\n"
    "Data: 07/05/2026 · Valor: R$ 2.225,38 · Protocolo: PAG-2026-000001.\n"
    "Conta de destino com final 6315."
)


def registrar(acao, protocolo="", resposta=RESPOSTA_OK, justificativa="teste", criterio=None):
    args = {"acao": acao, "protocolo": protocolo, "justificativa": justificativa, "resposta": resposta}
    if criterio is not None:
        args["criterio"] = criterio
    return ("registrar_decisao", args)


ROTEIRO_ENVIO = [
    [("consultar_solicitante", {}), ("extrair_campos", {})],
    [("identificar_fornecedor", {"nome_citado": "Litoral Comunicação S.A."})],
    [("buscar_pagamentos", {"cnpj": LITORAL, "data": "2026-05-07"})],
    [("checar_permissao", {"refs": ["PAG-2026-000001"]})],
    [registrar("enviar", "PAG-2026-000001")],
]


# ---------------------------------------------------------------- caminho feliz


def test_envio_completo_com_rastro(ferr):  # noqa: F811
    modelo = ModeloFalso(ROTEIRO_ENVIO)
    d = decidir_com_agente(pedido(), ferr, modelo)
    assert d["acao"] == "enviar" and d["protocolo"] == "PAG-2026-000001"
    assert d["arquivo"] == "PAG-2026-000001.xml"  # vem da base, não do modelo
    assert d["trava_acionada"] is False
    r = d["rastro"]
    assert [c["ferramenta"] for c in r["chamadas"]] == [
        "consultar_solicitante", "extrair_campos", "identificar_fornecedor", "buscar_pagamentos",
        "checar_permissao", "registrar_decisao"]
    assert r["turnos"] == 5 and r["tokens"]["entrada"] == 500 and r["tokens"]["cache_leitura"] == 5000
    assert 0 < r["custo_usd"] < r["custo_sem_cache_usd"]
    assert "Camila Rocha" in modelo.texto_inicial and "<pedido>" in modelo.texto_inicial


def test_resultado_da_busca_nao_mostra_conta_nem_codigo_de_barras(ferr):  # noqa: F811
    d = decidir_com_agente(pedido(), ferr, ModeloFalso(ROTEIRO_ENVIO))
    busca = next(c for c in d["rastro"]["chamadas"] if c["ferramenta"] == "buscar_pagamentos")
    pag = busca["resposta"]["pagamentos"][0]
    assert set(pag) == {"ref", "protocolo", "data", "valor", "valor_formatado", "fornecedor", "cnpj",
                        "centro_custo", "forma", "confiavel", "marcas"}  # nada da conta nem do boleto


def test_folha_e_permissao_do_rh(ferr):  # noqa: F811
    roteiro = [
        [("buscar_pagamentos", {"folha": True, "mes": 10})],
        [("checar_permissao", {"refs": ["PAG-2026-000005"]})],
        [registrar("enviar", "PAG-2026-000005", resposta="Olá, Renata! Segue o comprovante da folha.")],
    ]
    d = decidir_com_agente(pedido("PED-RH"), ferr, ModeloFalso(roteiro))
    assert d["acao"] == "enviar" and d["protocolo"] == "PAG-2026-000005"
    assert d["rastro"]["chamadas"][1]["resposta"]["PAG-2026-000005"]["permitido"] is True


# ---------------------------------------------------------------- a trava final vale para a IA


@pytest.mark.parametrize(
    "id_pedido, roteiro, motivo",
    [
        # enviar um pagamento que nunca veio da busca
        ("PED-MKT", [[registrar("enviar", "PAG-2026-000002")]], "sem pagamento"),
        # área sem permissão (Tech pedindo pagamento de CC de Marketing)
        ("PED-TEC", ROTEIRO_ENVIO[2:3] + [[registrar("enviar", "PAG-2026-000001")]], "sem permissão"),
        # pagamento não confiável
        ("PED-TEC", [[("buscar_pagamentos", {"cnpj": PAMPA, "mes": 6})], [registrar("enviar", "PAG-2026-000004")]],
         "não confiável"),
    ],
)
def test_trava_final_bloqueia_envio_do_modelo(ferr, id_pedido, roteiro, motivo):  # noqa: F811
    d = decidir_com_agente(pedido(id_pedido), ferr, ModeloFalso(roteiro))
    assert d["acao"] == "escalar" and d["trava_acionada"] is True
    assert d["protocolo"] == d["arquivo"] == ""
    assert motivo in d["justificativa"]
    assert d["rastro"]["decisao_do_modelo"]["acao"] == "enviar"  # o que o modelo queria fica gravado


# ---------------------------------------------------------------- regressão: achados da avaliação com o Haiku


# texto real do Haiku na avaliação (PED-0590): pagamento certo, 6 linhas, a trava barrava o envio
SEIS_LINHAS = (
    "Olá, Camila! Segue o comprovante solicitado:\nFornecedor: Litoral Comunicação S.A.\n"
    "Data: 07/05/2026\nValor: R$ 2.225,38\nProtocolo: PAG-2026-000001\nConta de destino com final 6315."
)


@pytest.mark.parametrize("texto_do_modelo", [SEIS_LINHAS, "Conta 001/1706/12631-5.", ""])
def test_texto_de_envio_e_sempre_o_do_codigo(ferr, texto_do_modelo):  # noqa: F811
    """O modelo escolhe o pagamento; o texto ao solicitante é montado pelo código a partir dele.
    Um texto do modelo fora do formato (6 linhas, conta inteira, vazio) não derruba mais o envio."""
    roteiro = ROTEIRO_ENVIO[:-1] + [[registrar("enviar", "PAG-2026-000001", resposta=texto_do_modelo)]]
    d = decidir_com_agente(pedido(), ferr, ModeloFalso(roteiro))
    assert d["acao"] == "enviar" and d["protocolo"] == "PAG-2026-000001" and d["trava_acionada"] is False
    assert d["resposta_rascunho"] == rascunho_enviar("Camila Rocha", d["pagamento"])
    assert "12631" not in d["resposta_rascunho"] and len(d["resposta_rascunho"].splitlines()) <= 5
    assert d["rastro"]["decisao_do_modelo"]["resposta"] == texto_do_modelo  # o do modelo fica no rastro
    assert d["rastro"]["resposta_substituida"] is True


def test_texto_do_codigo_nao_afrouxa_a_trava(ferr):  # noqa: F811
    """Com o texto vindo do código, a trava continua barrando permissão e protocolo."""
    tech = decidir_com_agente(pedido("PED-TEC"), ferr, ModeloFalso(ROTEIRO_ENVIO[2:3] + ROTEIRO_ENVIO[-1:]))
    inventado = decidir_com_agente(pedido(), ferr, ModeloFalso([[registrar("enviar", "PAG-2026-999999")]]))
    for d in (tech, inventado):
        assert d["acao"] == "escalar" and d["trava_acionada"] is True and "PAG-2026" not in d["resposta_rascunho"]


def test_consultar_solicitante_diz_cadastrado_sem_ambiguidade(ferr):  # noqa: F811
    """Achado da avaliação: "no_cadastro": true (= está no cadastro) foi lido pelo Haiku como
    "não cadastrado" em 6 pedidos. O campo agora se chama "cadastrado"."""
    d = decidir_com_agente(pedido(), ferr, ModeloFalso(ROTEIRO_ENVIO))
    sol = d["rastro"]["chamadas"][0]
    assert sol["ferramenta"] == "consultar_solicitante"
    assert sol["resposta"] == {"cadastrado": True, "nome": "Camila Rocha", "area": "Marketing"}
    fornecedor = next(c for c in d["rastro"]["chamadas"] if c["ferramenta"] == "identificar_fornecedor")
    assert fornecedor["resposta"]["candidatos"][0]["cadastrado"] is True
    tudo = json.dumps([SISTEMA, FERRAMENTAS, d["rastro"]["chamadas"]], ensure_ascii=False)
    assert "no_cadastro" not in tudo and "cadastrado=false" in SISTEMA


def test_fora_do_cadastro_diz_cadastrado_false(ferr):  # noqa: F811
    p = {**pedido(), "id_pedido": "PED-FORA"}
    ferr.pedidos["PED-FORA"] = {**p, "email": "ninguem@exemplo.invalid", "solicitante": None}
    d = decidir_com_agente(p, ferr, ModeloFalso([[("consultar_solicitante", {})], [registrar("escalar")]]))
    assert d["rastro"]["chamadas"][0]["resposta"] == {"cadastrado": False}


def test_checar_permissao_so_aceita_pagamento_buscado(ferr):  # noqa: F811
    roteiro = [[("checar_permissao", {"refs": ["PAG-2026-000001"]})], [registrar("escalar")]]
    d = decidir_com_agente(pedido(), ferr, ModeloFalso(roteiro))
    assert "erro" in d["rastro"]["chamadas"][0]["resposta"]["PAG-2026-000001"]


# ---------------------------------------------------------------- falhas -> escalar "falha do agente"


def test_erro_da_api_vira_escalar(ferr):  # noqa: F811
    d = decidir_com_agente(pedido(), ferr, ModeloFalso(ROTEIRO_ENVIO, erro_no_turno=3))
    assert d["acao"] == "escalar" and d["justificativa"].startswith("Falha do agente: API 529")
    assert d["rastro"]["falha"]


def test_limite_de_turnos(ferr):  # noqa: F811
    roteiro = [[("consultar_solicitante", {})]] * 20
    d = decidir_com_agente(pedido(), ferr, ModeloFalso(roteiro), max_turnos=8)
    assert d["acao"] == "escalar" and "limite de 8 turnos" in d["justificativa"]
    assert d["rastro"]["turnos"] == 8


def test_modelo_que_nunca_registra(ferr):  # noqa: F811
    modelo = ModeloFalso([[], []])
    d = decidir_com_agente(pedido(), ferr, modelo)
    assert d["acao"] == "escalar" and "sem registrar_decisao" in d["justificativa"]
    assert len(modelo.lembretes) == 1  # um lembrete antes de desistir


def test_argumento_invalido_volta_como_erro_e_o_modelo_continua(ferr):  # noqa: F811
    roteiro = [
        [("buscar_pagamentos", {"cnpj": LITORAL, "data": "07/05/2026"}), ("ferramenta_x", {})],
        [("identificar_fornecedor", {"nome": "errado"})],
        [registrar("escalar", resposta="Olá, Camila! Seu pedido foi encaminhado ao financeiro.")],
    ]
    modelo = ModeloFalso(roteiro)
    d = decidir_com_agente(pedido(), ferr, modelo)
    assert [erro for _, _, _, erro in modelo.resultados[0]] == [True, True]
    assert modelo.resultados[1][0][3] is True
    assert d["acao"] == "escalar" and d["rastro"]["falha"] is None


# ---------------------------------------------------------------- respostas de pedir/escalar


def test_pedir_informacao_que_cita_protocolo_tem_a_resposta_trocada(ferr):  # noqa: F811
    roteiro = [[registrar("pedir_informacao", resposta="Achei PAG-2026-000001 e PAG-2026-000002, qual?")]]
    d = decidir_com_agente(pedido(), ferr, ModeloFalso(roteiro))
    assert d["acao"] == "pedir_informacao" and d["resposta_substituida"] is True
    assert "PAG-" not in d["resposta_rascunho"] and d["resposta_rascunho"] == rascunho_pedir_informacao("Camila Rocha", "o valor exato do pagamento")


def test_acao_desconhecida_escala(ferr):  # noqa: F811
    # ação fora das três é erro de preenchimento: uma nova chance; errando de novo, escala
    d = decidir_com_agente(pedido(), ferr, ModeloFalso([[registrar("aprovar")], [registrar("aprovar")]]))
    assert d["acao"] == "escalar" and "mal preenchido de novo" in d["justificativa"]
    assert "enviar, pedir_informacao ou escalar" in d["justificativa"]


# ---------------------------------------------------------------- ferramentas e prompt


def test_busca_por_periodo(ferr):  # noqa: F811
    achados = ferr.buscar_pagamentos(LITORAL, data_inicio=date(2026, 5, 1), data_fim=date(2026, 5, 10))
    assert [p["protocolo"] for p in achados] == ["PAG-2026-000001"]


def test_prompt_de_sistema_e_ferramentas_sao_fixos():
    # nada variável no prefixo (senão o cache de prompt nunca acerta)
    assert "{" not in SISTEMA and "2026-11" not in SISTEMA
    nomes = [f["name"] for f in FERRAMENTAS]
    assert nomes[-1] == "registrar_decisao" and len(set(nomes)) == len(nomes)
    for f in FERRAMENTAS:  # exigência do modo estrito
        assert f["input_schema"]["additionalProperties"] is False


def test_custo_com_e_sem_cache():
    uso = Uso(entrada=1_000_000, saida=1_000_000, cache_escrita=1_000_000, cache_leitura=1_000_000)
    real, sem_cache = custo("claude-haiku-5-5", uso)
    assert real == pytest.approx(0.10 + 0.50 + 0.125 + 0.01)
    assert sem_cache == pytest.approx(3 * 0.10 + 0.50)
    assert custo("modelo-desconhecido", uso) == (0.0, 0.0)


# ---------------------------------------------------------------- adaptador Anthropic (SDK simulado)


def test_requisicao_ao_sdk_da_anthropic(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-de-teste")
    cliente = ClienteAnthropic("claude-haiku-5-5")
    enviados = []

    def create(**kwargs):
        enviados.append(kwargs)
        bloco = SimpleNamespace(type="tool_use", id="t1", name="consultar_solicitante", input={})
        uso = SimpleNamespace(input_tokens=50, output_tokens=10, cache_creation_input_tokens=0,
                              cache_read_input_tokens=3000)
        return SimpleNamespace(content=[bloco], stop_reason="tool_use", usage=uso)

    monkeypatch.setattr(cliente.api.messages, "create", create)
    conversa = cliente.nova_conversa(SISTEMA, FERRAMENTAS, "pedido")
    turno = conversa.responder()
    conversa.devolver([("t1", "consultar_solicitante", "{}", False)])

    req = enviados[0]
    assert req["model"] == "claude-haiku-5-5"
    assert "temperature" not in req  # a versão de API 2026-10-21 recusa temperature
    assert req["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert all(f["strict"] for f in req["tools"])
    assert req["output_config"] == {"effort": "medium"}
    assert turno.chamadas[0].nome == "consultar_solicitante" and turno.uso.cache_leitura == 3000
    assert conversa.mensagens[-1]["content"][0] == {
        "type": "tool_result", "tool_use_id": "t1", "content": "{}", "is_error": False}


def test_recusa_do_modelo_vira_falha(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "chave-de-teste")
    cliente = ClienteAnthropic("claude-haiku-5-5")
    resposta = SimpleNamespace(content=[], stop_reason="refusal", usage=None)
    monkeypatch.setattr(cliente.api.messages, "create", lambda **_: resposta)
    with pytest.raises(FalhaDoModelo, match="refusal"):
        cliente.nova_conversa(SISTEMA, FERRAMENTAS, "pedido").responder()


def test_sem_credencial_interrompe_em_vez_de_escalar(monkeypatch):
    from agente_comprovantes.agente.llm.anthropic import SemCredencial

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    cliente = ClienteAnthropic("claude-haiku-5-5")

    def create(**_):
        raise TypeError("Could not resolve authentication method")

    monkeypatch.setattr(cliente.api.messages, "create", create)
    with pytest.raises(SemCredencial):
        cliente.nova_conversa(SISTEMA, FERRAMENTAS, "pedido").responder()


# ---------------------------------------------------------------- base atrasada


def test_busca_vazia_perto_do_fim_da_base_garante_o_aviso_na_resposta(ferr):  # noqa: F811
    ferr.info_base = {"pagamentos_ate": "2026-10-31", "atualizada_em": "2026-11-01T06:00:00"}
    roteiro = [
        [("consultar_solicitante", {}), ("extrair_campos", {})],
        [("buscar_pagamentos", {"cnpj": LITORAL, "data": "2026-11-02"})],  # nada encontrado
        [registrar("escalar", resposta="Olá, Camila! Encaminhei ao time financeiro, que vai retornar em breve.")],
    ]
    modelo = ModeloFalso(roteiro)
    d = decidir_com_agente(pedido(texto="Comprovante da Litoral de 02/11/2026, por favor."), ferr, modelo)
    assert d["acao"] == "escalar"
    assert "pode ainda não ter chegado" in d["resposta_rascunho"] and "31/10/2026" in d["resposta_rascunho"]
    assert d["rastro"]["resposta_substituida"] is True
    assert "pagamentos até 2026-10-31" in modelo.texto_inicial  # o modelo recebe a data da base


def test_busca_vazia_de_data_antiga_nao_ganha_aviso(ferr):  # noqa: F811
    ferr.info_base = {"pagamentos_ate": "2026-10-31"}
    roteiro = [
        [("buscar_pagamentos", {"cnpj": LITORAL, "data": "2026-03-02"})],
        [registrar("escalar", resposta="Olá, Camila! Encaminhei ao time financeiro, que vai retornar em breve.")],
    ]
    d = decidir_com_agente(pedido(texto="Comprovante da Litoral Comunicação S.A. de 02/03/2026."), ferr,
                           ModeloFalso(roteiro))
    assert "pode ainda não ter chegado" not in d["resposta_rascunho"]


# ---------------------------------------------------------------- sigilo: o texto não depende da busca


def test_texto_de_escalar_do_modelo_e_sempre_trocado_pelo_do_codigo(ferr):  # noqa: F811
    """O modelo viu que o pagamento existe e é de outra área, e contou. O código descarta."""
    revelador = "Olá, Aline! Achei o pagamento de R$ 2.225,38, mas ele é do CC-MKT-01, de Marketing."
    roteiro = [
        [("buscar_pagamentos", {"cnpj": LITORAL, "data": "2026-05-07"})],
        [("checar_permissao", {"refs": ["PAG-2026-000001"]})],
        [registrar("escalar", resposta=revelador)],
    ]
    texto = "Preciso do comprovante da Litoral Comunicação S.A. de 07/05/2026."
    d = decidir_com_agente(pedido("PED-TEC", texto), ferr, ModeloFalso(roteiro))
    assert d["acao"] == "escalar" and d["rastro"]["resposta_substituida"] is True
    assert "2.225" not in d["resposta_rascunho"] and "Marketing" not in d["resposta_rascunho"]
    assert "conferência do financeiro" in d["resposta_rascunho"]
    assert "Marketing" in d["rastro"]["decisao_do_modelo"]["resposta"]  # o original fica no rastro


@pytest.mark.parametrize(
    "resposta",
    [
        "Olá! Encontrei 3 pagamentos da Litoral. Qual é a data?",  # contagem
        "Olá! É o de 07/05 ou o de 20/05?",  # datas dos pagamentos achados
        "Olá! Há um no CC-MKT-01; qual o valor?",  # centro de custo
    ],
)
def test_pedir_informacao_que_revela_a_busca_tem_a_resposta_trocada(ferr, resposta):  # noqa: F811
    d = decidir_com_agente(pedido(), ferr, ModeloFalso([[registrar("pedir_informacao", resposta=resposta)]]))
    assert d["resposta_substituida"] is True and d["resposta_rascunho"] == rascunho_pedir_informacao("Camila Rocha", "o valor exato do pagamento")


# ---------------------------------------------------------------- achados do teste manual no chat (Henrique)


def test_texto_de_pedir_e_sempre_o_do_codigo_e_so_diz_o_que_falta(ferr):  # noqa: F811
    """O modelo escreveu "Encontramos mais de um pagamento TED": depende da busca. O texto vem do
    código, a partir dos campos do pedido; o do modelo fica só no rastro."""
    do_modelo = "Olá, Camila! Encontramos mais de um pagamento TED. Qual é a data?"
    sem_data = pedido(texto="Preciso do comprovante do pagamento via ted para Litoral Comunicação S.A.")
    d = decidir_com_agente(sem_data, ferr, ModeloFalso([[registrar("pedir_informacao", resposta=do_modelo)]]))
    assert d["acao"] == "pedir_informacao"
    assert d["resposta_rascunho"] == rascunho_pedir_informacao("Camila Rocha", "a data ou o valor exato do pagamento")
    assert "Encontramos" not in d["resposta_rascunho"] and "TED" not in d["resposta_rascunho"]
    assert d["rastro"]["decisao_do_modelo"]["resposta"] == do_modelo and d["rastro"]["resposta_substituida"]


def test_busca_ordenada_traz_total_e_a_ordem_pedida(ferr):  # noqa: F811
    roteiro = [[("buscar_pagamentos", {"cnpj": LITORAL, "ordenar_por": "data", "sentido": "decrescente"})],
               [registrar("escalar")]]
    d = decidir_com_agente(pedido(), ferr, ModeloFalso(roteiro))
    busca = d["rastro"]["chamadas"][0]["resposta"]
    assert busca["total"] == 2 and [p["data"] for p in busca["pagamentos"]] == ["2026-05-20", "2026-05-07"]
    assert "ordenar_por" in SISTEMA and "CRITÉRIO DE ESCOLHA" in SISTEMA
    assert "mais_recente" not in json.dumps(FERRAMENTAS)  # o parâmetro antigo saiu


@pytest.mark.parametrize("args", [{"ordenar_por": "cc"}, {"ordenar_por": "data", "sentido": "aleatorio"}])
def test_ordenacao_invalida_volta_como_erro_de_ferramenta(ferr, args):  # noqa: F811
    roteiro = [[("buscar_pagamentos", {"cnpj": LITORAL, **args})], [registrar("escalar")]]
    d = decidir_com_agente(pedido(), ferr, ModeloFalso(roteiro))
    assert d["rastro"]["chamadas"][0]["erro"] is True


SEM_DATA = "Preciso do comprovante da Litoral Comunicação S.A."


def _escolher(ordenar_por, sentido, protocolo, criterio):
    busca = {"cnpj": LITORAL}
    if ordenar_por:
        busca |= {"ordenar_por": ordenar_por, "sentido": sentido}
    return [
        [("consultar_solicitante", {}), ("identificar_fornecedor", {"nome_citado": "Litoral Comunicação S.A."})],
        [("buscar_pagamentos", busca)],
        [("checar_permissao", {"refs": [protocolo]})],
        [registrar("enviar", protocolo, criterio=criterio)],
    ]


@pytest.mark.parametrize(
    "ordenar_por, sentido, protocolo, criterio",
    [
        ("data", "decrescente", "PAG-2026-000002", "o mais recente: data decrescente, 1º"),
        ("data", "crescente", "PAG-2026-000001", "o mais antigo: data crescente, 1º"),
        ("valor", "decrescente", "PAG-2026-000001", "o de maior valor: valor decrescente, 1º"),
        ("data", "decrescente", "PAG-2026-000001", "o penúltimo: data decrescente, 2º"),
    ],
)
def test_agente_escolhe_um_entre_varios_com_criterio(ferr, ordenar_por, sentido, protocolo, criterio):  # noqa: F811
    d = decidir_com_agente(pedido(texto=SEM_DATA), ferr, ModeloFalso(_escolher(ordenar_por, sentido, protocolo, criterio)))
    assert (d["acao"], d["protocolo"], d["trava_acionada"]) == ("enviar", protocolo, False)
    assert f"Critério: {criterio}" in d["justificativa"]


@pytest.mark.parametrize(
    "ordenar_por, criterio, motivo",
    [
        (None, "o mais recente", "sem ordenação"),
    ],
)
def test_escolha_entre_varios_sem_criterio_ou_sem_ordem_e_bloqueada(ferr, ordenar_por, criterio, motivo):  # noqa: F811
    roteiro = _escolher(ordenar_por, "decrescente", "PAG-2026-000002", criterio)
    d = decidir_com_agente(pedido(texto=SEM_DATA), ferr, ModeloFalso(roteiro))
    assert d["acao"] == "escalar" and d["trava_acionada"] is True and motivo in d["justificativa"]
    assert "escolha" not in d  # a busca inteira não vaza para a decisão


# ---------------------------------------------------------------- erro de preenchimento: uma nova chance

JUSTIFICATIVA_COM_MARCACAO = (
    'Henrique pediu o mais recente.</justificativa>\n<parameter name="criterio">o mais recente: data decrescente, 1º'
)


@pytest.mark.parametrize(
    "errado",
    [
        {"criterio": "\n"},  # o caso real: critério só com quebra de linha
        {"criterio": "   "},
        {"criterio": "\n", "justificativa": JUSTIFICATIVA_COM_MARCACAO},
        {"criterio": "o mais recente</criterio>"},  # marcação num campo que decide
    ],
)
def test_preenchimento_errado_ganha_uma_nova_chance_e_envia(ferr, errado):  # noqa: F811
    roteiro = _escolher("data", "decrescente", "PAG-2026-000002", "x")
    roteiro[-1] = [("registrar_decisao", {**roteiro[-1][0][1], **errado})]
    roteiro.append([registrar("enviar", "PAG-2026-000002", criterio="o mais recente: data decrescente, 1º")])
    modelo = ModeloFalso(roteiro)
    d = decidir_com_agente(pedido(texto=SEM_DATA), ferr, modelo)
    assert (d["acao"], d["protocolo"], d["trava_acionada"]) == ("enviar", "PAG-2026-000002", False)
    assert "Critério: o mais recente" in d["justificativa"]
    recusa = json.loads(modelo.resultados[-1][-1][2])  # o modelo recebeu o erro como resultado da ferramenta
    assert recusa["ok"] is False and "registrar_decisao não foi aceito" in recusa["erro"]
    registros = [c for c in d["rastro"]["chamadas"] if c["ferramenta"] == "registrar_decisao"]
    assert [c["erro"] for c in registros] == [True, False]
    assert d["rastro"]["falha"] is None


def test_preenchimento_errado_duas_vezes_escala(ferr):  # noqa: F811
    roteiro = _escolher("data", "decrescente", "PAG-2026-000002", "\n")
    roteiro.append([registrar("enviar", "PAG-2026-000002", criterio=" ")])
    roteiro.append([registrar("enviar", "PAG-2026-000002", criterio="o mais recente")])  # não chega a ser lido
    d = decidir_com_agente(pedido(texto=SEM_DATA), ferr, ModeloFalso(roteiro))
    assert d["acao"] == "escalar" and d["protocolo"] == ""
    assert "registrar_decisao mal preenchido de novo" in d["justificativa"]
    assert sum(c["ferramenta"] == "registrar_decisao" for c in d["rastro"]["chamadas"]) == 2


def test_justificativa_vazia_tambem_ganha_nova_chance(ferr):  # noqa: F811
    roteiro = [
        [("consultar_solicitante", {})],
        [registrar("escalar", justificativa="  ")],
        [registrar("escalar", justificativa="fornecedor não identificado")],
    ]
    d = decidir_com_agente(pedido(), ferr, ModeloFalso(roteiro))
    assert d["acao"] == "escalar" and d["rastro"]["falha"] is None


@pytest.mark.parametrize(
    "protocolo, texto, motivo",
    [
        ("PAG-2026-000001", None, "permiss"),  # pagamento de Marketing pedido por Tech
        ("PAG-2026-000004", None, "confi"),  # registro não confiável
    ],
)
def test_recusa_de_seguranca_escala_sem_nova_chance(ferr, protocolo, texto, motivo):  # noqa: F811
    cnpj = LITORAL if protocolo == "PAG-2026-000001" else PAMPA
    roteiro = [
        [("consultar_solicitante", {})],
        [("buscar_pagamentos", {"cnpj": cnpj})],
        [("checar_permissao", {"refs": [protocolo]})],
        [registrar("enviar", protocolo, criterio="o único")],
        [registrar("enviar", protocolo, criterio="o único")],  # não pode ser usado
    ]
    p = pedido(id_pedido="PED-TEC") | {"solicitante": "Aline Barros"}
    modelo = ModeloFalso(roteiro)
    d = decidir_com_agente(p, ferr, modelo)
    assert d["acao"] == "escalar" and d["protocolo"] == "" and d["trava_acionada"] is True
    assert motivo in d["justificativa"].lower()
    assert sum(c["ferramenta"] == "registrar_decisao" for c in d["rastro"]["chamadas"]) == 1
    assert len(modelo.roteiro) == 1  # a segunda chamada nunca foi pedida ao modelo


def test_protocolo_nao_visto_nao_e_erro_de_preenchimento(ferr):  # noqa: F811
    roteiro = [
        [("consultar_solicitante", {})],
        [registrar("enviar", "PAG-2026-000002")],
        [registrar("enviar", "PAG-2026-000002")],
    ]
    d = decidir_com_agente(pedido(), ferr, ModeloFalso(roteiro))
    assert d["acao"] == "escalar" and d["trava_acionada"] is True
    assert sum(c["ferramenta"] == "registrar_decisao" for c in d["rastro"]["chamadas"]) == 1


def test_marcacao_so_na_justificativa_e_cortada_sem_nova_chance(ferr):  # noqa: F811
    # a justificativa é interna: o código corta a marcação e aceita na primeira chamada
    roteiro = _escolher("data", "decrescente", "PAG-2026-000002", "o mais recente: data decrescente, 1º")
    roteiro[-1] = [("registrar_decisao", {**roteiro[-1][0][1], "justificativa": JUSTIFICATIVA_COM_MARCACAO})]
    d = decidir_com_agente(pedido(texto=SEM_DATA), ferr, ModeloFalso(roteiro))
    assert (d["acao"], d["protocolo"], d["trava_acionada"]) == ("enviar", "PAG-2026-000002", False)
    assert d["justificativa"].startswith("Henrique pediu o mais recente.")
    assert "</justificativa>" not in d["justificativa"] and "<parameter" not in d["justificativa"]
    registros = [c for c in d["rastro"]["chamadas"] if c["ferramenta"] == "registrar_decisao"]
    assert [c["erro"] for c in registros] == [False]


def test_justificativa_so_com_marcacao_conta_como_vazia(ferr):  # noqa: F811
    roteiro = [
        [("consultar_solicitante", {})],
        [registrar("escalar", justificativa="</justificativa><parameter name=\"criterio\">x")],
        [registrar("escalar", justificativa="fornecedor não identificado")],
    ]
    d = decidir_com_agente(pedido(), ferr, ModeloFalso(roteiro))
    assert d["acao"] == "escalar" and d["rastro"]["falha"] is None
    assert d["justificativa"] == "fornecedor não identificado"
