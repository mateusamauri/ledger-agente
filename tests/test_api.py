"""API do Ledger (FastAPI), de ponta a ponta com o TestClient: sem chave, sem rede, sem navegador.

Usa a base sintética de demonstração. O núcleo é o mesmo do chat (tests/test_chat.py); aqui o
foco é a casca: sessão, identidade vinda do servidor, o que sai da API e as proteções da web.
"""

import csv
import json
import logging
from datetime import date

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from agente_comprovantes import api, chat, demo  # noqa: E402
from agente_comprovantes.atualizacao import atualizar  # noqa: E402

from .test_chat import ModeloFalso, _roteiro_ambiguo  # noqa: E402

BIA = "bia.teixeira@demo.example"  # Marketing
CAIO = "caio.nunes@demo.example"  # Tech


@pytest.fixture
def caminhos(tmp_path):
    return demo.criar_base_demo(tmp_path / "demo")


def cliente(
    caminhos, visao_financeiro=False, ambiente=None, fabrica_cliente=None, motor_servidor="regras"
) -> TestClient:
    app = api.criar_app(
        caminhos["processado"],
        caminhos["cadastro"],
        caminhos["saida"],
        visao_financeiro=visao_financeiro,
        motor_servidor=motor_servidor,
        ambiente=ambiente if ambiente is not None else {},  # sem chave, mesmo que haja .env
        checar_ollama=lambda host: (False, "fora do ar"),
        fabrica_cliente=fabrica_cliente,
    )
    return TestClient(app)


def entrar(c: TestClient, email=BIA) -> TestClient:
    assert c.post("/api/entrar", json={"email": email}).status_code == 200
    return c


def conversa(c: TestClient) -> str:
    return c.post("/api/conversas").json()["id"]


def mandar(c: TestClient, id_conversa: str, texto: str, **extra):
    return c.post(f"/api/conversas/{id_conversa}/mensagens", json={"texto": texto, **extra})


# ---------------------------------------------------------------- saúde, base, login


def test_saude_e_status_da_base(caminhos):
    c = cliente(caminhos)
    assert c.get("/health").json()["status"] == "ok"
    base = c.get("/api/base").json()
    assert set(base) == {"versao_base", "atualizada_em", "pagamentos_ate", "rodape"}
    assert base["pagamentos_ate"] == "2026-11-28" and "pagamentos até 28/11/2026" in base["rodape"]


def test_lista_de_quem_pode_entrar_vem_do_cadastro(caminhos):
    pessoas = cliente(caminhos).get("/api/solicitantes").json()
    assert [p["nome"] for p in pessoas] == ["Bia Teixeira", "Caio Nunes", "Duda Prado"]


def test_sem_sessao_nao_conversa_e_fora_do_cadastro_nao_entra(caminhos):
    c = cliente(caminhos)
    assert c.post("/api/conversas").status_code == 401
    assert c.post("/api/entrar", json={"email": "intrusa@demo.example"}).status_code == 403
    assert c.get("/api/sessao").json()["pessoa"] is None


def test_cookie_de_sessao_e_httponly_e_samesite_strict(caminhos):
    r = cliente(caminhos).post("/api/entrar", json={"email": BIA})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert "marketing" not in cookie and "bia" not in cookie  # só um identificador aleatório


def test_sem_a_variavel_a_sessao_nao_mostra_motores(caminhos):
    s = entrar(cliente(caminhos)).get("/api/sessao").json()
    assert s["pessoa"] == {"email": BIA, "nome": "Bia Teixeira", "area": "Marketing"}
    assert s["visao_financeiro"] is False
    assert "motores" not in s and "motor_padrao" not in s


def test_com_a_variavel_a_sessao_mostra_motores_sem_quebrar_quando_falta_algum(caminhos):
    s = entrar(cliente(caminhos, visao_financeiro=True)).get("/api/sessao").json()
    assert s["motor_padrao"] == "regras" and s["visao_financeiro"] is True
    disponivel = {m["id"]: m["disponivel"] for m in s["motores"]}
    assert disponivel == {"regras": True, "ollama": False, "claude": False}
    assert all(m["aviso"] for m in s["motores"] if not m["disponivel"])


# ---------------------------------------------------------------- as três ações


def test_envio_com_cartao(caminhos):
    c = entrar(cliente(caminhos))
    r = mandar(c, conversa(c), demo.PEDIDO_ENVIO).json()
    assert r["acao"] == "enviar" and r["encerrada"] is False  # aberta para correção ("não, foi pix")
    assert r["cartao"] == {
        "protocolo": "PAG-2026-900004",
        "fornecedor": "Delta Eventos ME",
        "data": "25/11/2026",
        "valor": "R$ 7.650,00",
        "conta": "final 8876",
    }
    # a API devolve o texto completo; só a página o encurta quando há cartão
    assert "Data: 25/11/2026" in r["resposta"] and "Protocolo: PAG-2026-900004" in r["resposta"]
    assert "99887" not in json.dumps(r)  # a conta nunca sai inteira
    assert (caminhos["saida"] / "rastros_chat.jsonl").exists()


def test_pedir_informacao_e_a_resposta_na_mesma_conversa(caminhos):
    c = entrar(cliente(caminhos))
    cid = conversa(c)
    r1 = mandar(c, cid, demo.PEDIDO_AMBIGUO).json()
    assert r1["acao"] == "pedir_informacao" and r1["encerrada"] is False and r1["cartao"] is None
    assert "valor exato" in r1["resposta"]
    r2 = mandar(c, cid, demo.RESPOSTA_AMBIGUO).json()
    assert r2["acao"] == "enviar" and r2["cartao"]["protocolo"] == "PAG-2026-900001" and r2["volta"] == 2
    r3 = mandar(c, cid, "não, foi o de 1.215,40").json()  # correção depois do envio
    assert r3["acao"] == "enviar" and r3["cartao"]["protocolo"] == "PAG-2026-900002"
    assert r3["volta"] == 3 and r3["encerrada"] is True  # 3 decisões: limite da conversa
    assert mandar(c, cid, "mais uma").status_code == 409  # encerrada: começa outra


def test_escalar_vai_para_a_fila_humana(caminhos):
    c = entrar(cliente(caminhos))
    r = mandar(c, conversa(c), demo.PEDIDO_OUTRA_AREA).json()
    assert r["acao"] == "escalar" and r["cartao"] is None and "financeiro" in r["resposta"]
    fila = list(csv.DictReader(open(caminhos["saida"] / "fila_humana.csv", encoding="utf-8")))
    assert len(fila) == 1 and fila[0]["area"] == "Marketing"


def test_limite_de_voltas_escala_com_motivo_explicado(caminhos):
    c = entrar(cliente(caminhos))
    cid = conversa(c)
    acoes = [
        mandar(c, cid, t).json() for t in (demo.PEDIDO_AMBIGUO, "não lembro", "acho que foi em novembro")
    ]
    assert [r["acao"] for r in acoes] == ["pedir_informacao", "pedir_informacao", "escalar"]
    assert "ao longo da nossa conversa" in acoes[-1]["resposta"] and acoes[-1]["encerrada"]


def test_limite_de_voltas_com_modelo_falso(caminhos):
    modelo = ModeloFalso(_roteiro_ambiguo() * 3)
    c = entrar(
        cliente(
            caminhos,
            ambiente={"ANTHROPIC_API_KEY": "x"},
            fabrica_cliente=lambda m: modelo,
            motor_servidor="claude",
        )
    )
    cid = conversa(c)
    acoes = [
        mandar(c, cid, t).json()["acao"]
        for t in (demo.PEDIDO_AMBIGUO, "não lembro", "acho que foi em novembro")
    ]
    assert acoes == ["pedir_informacao", "pedir_informacao", "escalar"]
    assert "Complemento: não lembro" in modelo.textos_iniciais[2]


# ---------------------------------------------------------------- identidade: do servidor, nunca do corpo


def test_a_area_vem_da_sessao_e_nao_do_corpo_da_requisicao(caminhos):
    """Bia (Marketing) tenta se passar por Caio (Tech) no corpo: a API ignora e decide como Bia."""
    c = entrar(cliente(caminhos), BIA)
    r = mandar(c, conversa(c), demo.PEDIDO_OUTRA_AREA, email=CAIO, area="Tech", solicitante="Caio Nunes")
    assert r.status_code == 200 and r.json()["acao"] == "escalar" and r.json()["cartao"] is None
    rastro = json.loads((caminhos["saida"] / "rastros_chat.jsonl").read_text(encoding="utf-8"))
    assert rastro["solicitante"] == "Bia Teixeira" and rastro["area"] == "Marketing"

    # o mesmo pedido, com o Caio logado de verdade, é enviado: a diferença está só na sessão
    c2 = entrar(cliente(caminhos), CAIO)
    assert mandar(c2, conversa(c2), demo.PEDIDO_OUTRA_AREA).json()["acao"] == "enviar"


def test_conversa_de_outra_sessao_nao_e_encontrada(caminhos):
    app_c = cliente(caminhos)
    bia = entrar(app_c, BIA)
    cid = conversa(bia)
    caio = entrar(TestClient(app_c.app), CAIO)
    assert mandar(caio, cid, demo.PEDIDO_ENVIO).status_code == 404


def test_trocar_de_pessoa_descarta_a_sessao_anterior(caminhos):
    c = entrar(cliente(caminhos), BIA)
    cid = conversa(c)
    entrar(c, CAIO)
    assert mandar(c, cid, demo.PEDIDO_ENVIO).status_code == 404


# ---------------------------------------------------------------- sigilo


SEGREDOS_DA_OUTRA_AREA = ("PAG-2026-900003", "12.900", "12900", "CC-TEC-01", "Tech", "23790")


def test_sem_a_variavel_nenhuma_resposta_revela_a_busca(caminhos):
    """Sem LEDGER_VISAO_FINANCEIRO, nada do que a busca encontrou sai da API: nem protocolo,
    valor ou CC do pagamento de outra área, nem justificativa interna, nem rastro."""
    c = entrar(cliente(caminhos))
    r = mandar(c, conversa(c), demo.PEDIDO_OUTRA_AREA)
    corpo = r.text
    assert r.json()["acao"] == "escalar"
    for segredo in SEGREDOS_DA_OUTRA_AREA:
        assert segredo not in corpo, segredo
    assert set(r.json()) == {"acao", "rotulo", "resposta", "cartao", "encerrada", "volta", "base"}

    # pergunta: nada dos dois pagamentos candidatos (nem protocolo, nem valor)
    p = mandar(c, conversa(c), demo.PEDIDO_AMBIGUO).text
    for segredo in ("PAG-2026-900001", "PAG-2026-900002", "4.380", "1.215", "CC-MKT-01"):
        assert segredo not in p, segredo
    assert "como_decidi" not in p and "justificativa" not in p


def test_status_da_base_nao_expoe_caminhos_do_servidor(caminhos):
    c = cliente(caminhos)
    for caminho in ("/api/base", "/health", "/api/sessao"):
        assert str(caminhos["cadastro"].name) not in c.get(caminho).text


def test_com_a_variavel_a_api_devolve_o_como_decidi(caminhos):
    c = entrar(cliente(caminhos, visao_financeiro=True))
    r = mandar(c, conversa(c), demo.PEDIDO_OUTRA_AREA).json()
    cd = r["como_decidi"]
    assert "PAG-2026-900003" in json.dumps(cd) and "CC-TEC-01 pertence a Tech" in cd["justificativa"]
    assert [p["ferramenta"] for p in cd["passos"]][0] == "extrair_campos"
    assert c.get("/api/sessao").json()["visao_financeiro"] is True


# ---------------------------------------------------------------- motor: do servidor, não de quem pede


def _motor_do_rastro(caminhos) -> str:
    linhas = (caminhos["saida"] / "rastros_chat.jsonl").read_text(encoding="utf-8").splitlines()
    return json.loads(linhas[-1])["motor"]


def _fabrica_proibida(modelo):
    raise AssertionError("o navegador não pode escolher o motor sem a visão do financeiro")


def test_sem_a_variavel_a_api_ignora_o_motor_vindo_do_navegador(caminhos):
    c = entrar(cliente(caminhos, ambiente={"ANTHROPIC_API_KEY": "x"}, fabrica_cliente=_fabrica_proibida))
    r = mandar(c, conversa(c), demo.PEDIDO_ENVIO, motor="claude")
    assert r.status_code == 200 and r.json()["acao"] == "enviar"
    assert _motor_do_rastro(caminhos) == "regras"  # LEDGER_MOTOR (padrão: regras)


def test_sem_a_variavel_vale_o_motor_do_servidor(caminhos):
    modelo = ModeloFalso(_roteiro_ambiguo())
    c = entrar(
        cliente(
            caminhos,
            ambiente={"ANTHROPIC_API_KEY": "x"},
            fabrica_cliente=lambda m: modelo,
            motor_servidor="claude",
        )
    )
    r = mandar(c, conversa(c), demo.PEDIDO_AMBIGUO, motor="regras")  # pedido do navegador: ignorado
    assert r.json()["acao"] == "pedir_informacao" and _motor_do_rastro(caminhos) == "claude"


def test_motor_do_servidor_indisponivel_cai_para_regras_e_avisa_so_no_log(caminhos, caplog):
    c = entrar(cliente(caminhos, motor_servidor="claude"))  # sem chave
    with caplog.at_level(logging.WARNING, logger="ledger.api"):
        r = mandar(c, conversa(c), demo.PEDIDO_ENVIO)
    assert r.status_code == 200 and r.json()["acao"] == "enviar"
    assert _motor_do_rastro(caminhos) == "regras"
    assert any("claude indisponível" in m and "ANTHROPIC_API_KEY" in m for m in caplog.messages)
    for tecnico in ("ANTHROPIC", "indisponível", "claude", "Claude"):
        assert tecnico not in r.text  # nada técnico na tela


def test_ledger_motor_vem_do_ambiente(caminhos, monkeypatch, tmp_path, caplog):
    monkeypatch.chdir(tmp_path)  # sem .env
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("LEDGER_VISAO_FINANCEIRO", raising=False)
    monkeypatch.setenv("LEDGER_MOTOR", "claude")
    monkeypatch.setenv("PASTA_PROCESSADO", str(caminhos["processado"]))
    monkeypatch.setenv("CADASTRO", str(caminhos["cadastro"]))
    monkeypatch.setenv("PASTA_SAIDA", str(caminhos["saida"]))
    c = entrar(TestClient(api.criar_app_do_ambiente()))
    with caplog.at_level(logging.WARNING, logger="ledger.api"):
        assert mandar(c, conversa(c), demo.PEDIDO_ENVIO).json()["acao"] == "enviar"
    assert _motor_do_rastro(caminhos) == "regras" and "claude indisponível" in caplog.text


def test_com_a_variavel_o_financeiro_escolhe_o_motor(caminhos):
    modelo = ModeloFalso(_roteiro_ambiguo())
    c = entrar(
        cliente(
            caminhos,
            visao_financeiro=True,
            ambiente={"ANTHROPIC_API_KEY": "x"},
            fabrica_cliente=lambda m: modelo,
        )
    )
    r = mandar(c, conversa(c), demo.PEDIDO_AMBIGUO, motor="claude").json()
    assert r["acao"] == "pedir_informacao" and r["como_decidi"]["motor"].startswith("Claude")
    assert _motor_do_rastro(caminhos) == "claude"


def test_com_a_variavel_motor_indisponivel_e_recusado_sem_quebrar(caminhos):
    c = entrar(cliente(caminhos, visao_financeiro=True))
    r = mandar(c, conversa(c), demo.PEDIDO_ENVIO, motor="claude")
    assert r.status_code == 400 and "ANTHROPIC_API_KEY" in r.json()["detail"]


# ---------------------------------------------------------------- proteções da web


def test_limite_de_1000_caracteres_validado_na_api(caminhos):
    c = entrar(cliente(caminhos))
    cid = conversa(c)
    r = mandar(c, cid, "x" * (chat.MAX_CARACTERES + 1))
    assert r.status_code == 422 and "máximo 1000" in r.json()["detail"]
    assert mandar(c, cid, "   ").status_code == 422
    assert not (caminhos["saida"] / "rastros_chat.jsonl").exists()  # nada chegou à decisão


def test_sem_cors(caminhos):
    c = cliente(caminhos)
    r = c.options(
        "/api/entrar",
        headers={"Origin": "https://outro-site.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}
    r = c.get("/api/base", headers={"Origin": "https://outro-site.example"})
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}


def test_pagina_servida_com_cabecalhos_de_seguranca(caminhos):
    c = cliente(caminhos)
    r = c.get("/")
    assert r.status_code == 200 and "<title>Ledger" in r.text
    csp = r.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp
    assert r.headers["x-content-type-options"] == "nosniff"
    for arquivo in ("app.js", "estilo.css", "icone.svg"):
        assert c.get(f"/static/{arquivo}").status_code == 200


def test_a_pagina_nunca_poe_texto_como_html():
    """Proteção contra XSS: todo texto entra por textContent. Nenhuma API que interpreta HTML."""
    js = (api.PASTA_STATIC / "app.js").read_text(encoding="utf-8")
    for proibido in (
        "innerHTML",
        "outerHTML",
        "insertAdjacentHTML",
        "document.write",
        "eval(",
        "new Function",
    ):
        assert proibido not in js, proibido
    assert "textContent" in js
    html = (api.PASTA_STATIC / "index.html").read_text(encoding="utf-8")
    assert "<script>" not in html and "onclick" not in html.lower()  # nada inline (a CSP bloquearia)
    # o interruptor da visão do financeiro começa com hidden; o CSS não pode desfazer isso
    assert 'id="caixa-visao" class="interruptor" hidden' in html
    css = (api.PASTA_STATIC / "estilo.css").read_text(encoding="utf-8")
    assert "[hidden] { display: none !important; }" in css


# ---------------------------------------------------------------- base nova sem reiniciar


def test_base_nova_vale_sem_reiniciar_o_servidor(caminhos):
    c = entrar(cliente(caminhos))
    pedido = "Preciso do comprovante do pagamento de 14/12/2026 da Delta Eventos ME, no valor de R$ 321,00."
    assert mandar(c, conversa(c), pedido).json()["acao"] == "escalar"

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

    assert c.get("/api/base").json()["pagamentos_ate"] == "2026-12-14"
    r = mandar(c, conversa(c), pedido).json()
    assert r["acao"] == "enviar" and r["cartao"]["protocolo"] == "PAG-2026-990001"
    assert "pagamentos até 14/12/2026" in r["base"]["rodape"]
