"""A API do Ledger: a porta de entrada para qualquer canal (a página de chat, um portal, o Slack).

Uso:
    python scripts/servidor.py                     # http://127.0.0.1:8000
    uvicorn agente_comprovantes.api:criar_app_do_ambiente --factory

A API NÃO tem política própria. Cada mensagem chama `chat.atender`, que chama a mesma decisão
do modo em lote (regras ou agente), com a mesma trava final e o mesmo sigilo da resposta. O que
fica aqui é só a casca:
- sessão: um cookie com um identificador aleatório; quem entrou e as conversas ficam no
  servidor. O navegador nunca diz quem é nem de que área é: a área vem do cadastro, a cada
  decisão (campos como "email" ou "area" no corpo da requisição são ignorados);
- o que cada perfil vê: quem pede recebe a ação, o texto e, no envio, o cartão. O "Como decidi"
  (o que a busca encontrou, inclusive pagamentos de outras áreas) só sai da API se o servidor
  for iniciado com LEDGER_VISAO_FINANCEIRO=1;
- motor: quem pede não vê nem escolhe. Vale o motor do servidor (LEDGER_MOTOR, padrão "regras");
  se ele estiver indisponível, cai para regras e o motivo vai só para o log do servidor. Só com
  a visão do financeiro a API mostra os motores e aceita o campo "motor" do navegador;
- proteções da web: sem CORS (só a própria origem), limite de 1.000 caracteres, cookie
  HttpOnly + SameSite=Strict, cabeçalhos de segurança (CSP sem script inline).

Endpoints:
    GET  /health                              saúde (a base abre?)
    GET  /api/base                            versão da base e rodapé
    GET  /api/solicitantes                    quem pode entrar (demo do login)
    POST /api/entrar        {email}           login da demo (em produção, SSO)
    POST /api/sair
    GET  /api/sessao                          quem entrou, motores, se há visão do financeiro
    POST /api/conversas                       inicia uma conversa
    POST /api/conversas/{id}/mensagens  {texto, motor}
"""

import logging
import os
import secrets
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import chat
from .politica import ENVIAR, ESCALAR, PEDIR

PASTA_STATIC = Path(__file__).parent / "static"
log = logging.getLogger("ledger.api")
COOKIE = "ledger_sessao"
MAX_SESSOES = 500  # sessões em memória; a mais antiga sai primeiro
MAX_CONVERSAS = 20  # por sessão
SEGUNDOS_MOTORES = 30  # o Ollama pode subir com o servidor no ar: revisto a cada 30 s

ROTULO_ACAO = {
    ENVIAR: "Comprovante enviado",
    PEDIR: "Preciso de uma informação",
    ESCALAR: "Encaminhado ao financeiro",
}

# CSP: só arquivos da própria origem; nenhum script ou estilo inline, nada de fora
CABECALHOS_SEGURANCA = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
}


# ------------------------------------------------------------ corpo das requisições


class Entrar(BaseModel):
    email: str


class Mensagem(BaseModel):
    """Só o texto e o motor. Qualquer outro campo (email, area, solicitante…) é ignorado, e o
    motor também, se a visão do financeiro estiver desligada."""

    texto: str
    motor: str | None = None


# ------------------------------------------------------------ sessões (no servidor)


@dataclass
class Sessao:
    email: str
    conversas: OrderedDict = field(default_factory=OrderedDict)  # id_pedido -> chat.Conversa


class Sessoes:
    """Sessões em memória, guardadas pelo identificador aleatório do cookie."""

    def __init__(self, maximo: int = MAX_SESSOES):
        self._dados: OrderedDict[str, Sessao] = OrderedDict()
        self._trava = threading.Lock()
        self._maximo = maximo

    def criar(self, email: str) -> str:
        token = secrets.token_urlsafe(32)
        with self._trava:
            self._dados[token] = Sessao(email)
            while len(self._dados) > self._maximo:
                self._dados.popitem(last=False)
        return token

    def obter(self, token: str | None) -> Sessao | None:
        if not token:
            return None
        with self._trava:
            return self._dados.get(token)

    def remover(self, token: str | None) -> None:
        with self._trava:
            self._dados.pop(token or "", None)


# ------------------------------------------------------------ a aplicação


def criar_app(
    pasta_processado: Path,
    cadastro: Path | None = None,
    pasta_saida: Path = Path("saida"),
    *,
    visao_financeiro: bool = False,
    motor_servidor: str = chat.REGRAS,
    ambiente: dict | None = None,
    checar_ollama=chat.ollama_no_ar,
    fabrica_cliente=None,
) -> FastAPI:
    """Monta a API sobre uma base publicada.

    `motor_servidor` é o motor de quem pede (LEDGER_MOTOR): regras, ollama ou claude.
    `ambiente`, `checar_ollama` e `fabrica_cliente` existem para os testes (modelo falso, sem
    chave e sem rede). Em uso normal vêm do ambiente e de `llm.criar_cliente`.
    """
    ferr = chat.abrir_ferramentas(Path(pasta_processado), Path(cadastro) if cadastro else None)
    pasta_saida = Path(pasta_saida)
    sessoes = Sessoes()
    trava_base = threading.Lock()  # troca de versão e gravação dos arquivos: um por vez
    clientes: dict[str, object] = {}
    cache_motores = {"em": 0.0, "lista": []}

    if fabrica_cliente is None:
        from .llm import criar_cliente as fabrica_cliente

    def base_em_dia() -> None:
        """Base nova publicada com o servidor no ar? Passa a valer na próxima requisição."""
        with trava_base:
            ferr.conferir_versao()

    def motores() -> list[chat.Motor]:
        if time.monotonic() - cache_motores["em"] > SEGUNDOS_MOTORES or not cache_motores["lista"]:
            cache_motores["lista"] = chat.motores(ambiente, checar_ollama)
            cache_motores["em"] = time.monotonic()
        return cache_motores["lista"]

    def motor_do_servidor() -> chat.Motor:
        """O motor configurado no servidor; indisponível ou desconhecido, cai para regras. O
        motivo vai para o log do servidor, nunca para a tela."""
        lista = motores()
        regras = next(m for m in lista if m.id == chat.REGRAS)
        motor = next((m for m in lista if m.id == motor_servidor), None)
        if motor is None:
            log.warning("LEDGER_MOTOR=%r desconhecido; usando o motor de regras", motor_servidor)
            return regras
        if not motor.disponivel:
            log.warning("motor %s indisponível (%s); usando o motor de regras", motor.id, motor.aviso)
            return regras
        return motor

    def info_base() -> dict:
        """Só o que é público (aparece no rodapé). O caminho do cadastro no servidor não sai."""
        i = ferr.info_base
        return {
            "versao_base": i.get("versao_base"),
            "atualizada_em": i.get("atualizada_em"),
            "pagamentos_ate": i.get("pagamentos_ate"),
            "rodape": chat.rodape(i),
        }

    def sessao_de(request: Request) -> Sessao:
        sessao = sessoes.obter(request.cookies.get(COOKIE))
        if sessao is None:
            raise HTTPException(401, "Entre antes de pedir um comprovante.")
        return sessao

    app = FastAPI(title="Ledger", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def cabecalhos(request: Request, call_next):
        resposta = await call_next(request)
        resposta.headers.update(CABECALHOS_SEGURANCA)
        if request.url.path.startswith("/api/"):
            resposta.headers["Cache-Control"] = "no-store"
        return resposta

    # -------------------------------------------------------- saúde e base

    @app.get("/health")
    def saude():
        return {"status": "ok", "versao_base": ferr.versao_base}

    @app.get("/api/base")
    def base():
        base_em_dia()
        return info_base()

    # -------------------------------------------------------- identidade (demo do login)

    @app.get("/api/solicitantes")
    def listar_solicitantes():
        """Na demo, a lista de quem pode entrar. Em produção, isto não existe: o SSO diz quem é."""
        base_em_dia()
        return [{"email": s["email"], "nome": s["nome"], "area": s["area"]} for s in chat.solicitantes(ferr)]

    @app.post("/api/entrar")
    def entrar(corpo: Entrar, request: Request, response: Response):
        base_em_dia()
        pessoa = next(
            (s for s in chat.solicitantes(ferr) if s["email"].lower() == corpo.email.strip().lower()), None
        )
        if pessoa is None:
            raise HTTPException(403, "Pessoa fora do cadastro.")
        sessoes.remover(request.cookies.get(COOKIE))  # trocar de pessoa descarta a sessão anterior
        token = sessoes.criar(pessoa["email"])
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict", path="/")
        return {"nome": pessoa["nome"], "area": pessoa["area"]}

    @app.post("/api/sair")
    def sair(request: Request, response: Response):
        sessoes.remover(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/")
        return {"ok": True}

    @app.get("/api/sessao")
    def ver_sessao(request: Request):
        base_em_dia()
        sessao = sessoes.obter(request.cookies.get(COOKIE))
        pessoa = sessao and next((s for s in chat.solicitantes(ferr) if s["email"] == sessao.email), None)
        corpo = {
            "pessoa": {"email": pessoa["email"], "nome": pessoa["nome"], "area": pessoa["area"]}
            if pessoa
            else None,
            "visao_financeiro": visao_financeiro,
            "max_caracteres": chat.MAX_CARACTERES,
            "base": info_base(),
        }
        if visao_financeiro:  # quem pede não vê os motores nem por que algum está fora do ar
            corpo["motores"] = [
                {"id": m.id, "rotulo": m.rotulo, "disponivel": m.disponivel, "aviso": m.aviso}
                for m in motores()
            ]
            corpo["motor_padrao"] = motor_do_servidor().id
        return corpo

    # -------------------------------------------------------- conversa

    @app.post("/api/conversas")
    def iniciar_conversa(request: Request):
        sessao = sessao_de(request)
        conversa = chat.Conversa(sessao.email)
        sessao.conversas[conversa.id_pedido] = conversa
        while len(sessao.conversas) > MAX_CONVERSAS:
            sessao.conversas.popitem(last=False)
        return {"id": conversa.id_pedido}

    @app.post("/api/conversas/{id_conversa}/mensagens")
    def enviar_mensagem(id_conversa: str, corpo: Mensagem, request: Request):
        sessao = sessao_de(request)
        conversa = sessao.conversas.get(id_conversa)
        if conversa is None:  # inexistente ou de outra sessão: a mesma resposta
            raise HTTPException(404, "Conversa não encontrada.")
        if conversa.encerrada:
            raise HTTPException(409, "Esta conversa foi encerrada. Comece outra.")
        try:
            texto = chat.validar_mensagem(corpo.texto)
        except chat.MensagemInvalida as e:
            raise HTTPException(422, str(e)) from None

        motor = motor_do_servidor()
        if visao_financeiro and corpo.motor:  # só o financeiro escolhe o motor
            motor = next((m for m in motores() if m.id == corpo.motor), None)
            if motor is None or not motor.disponivel:
                aviso = f": {motor.aviso}" if motor else ""
                raise HTTPException(400, f"Motor {corpo.motor} indisponível{aviso}.")
        cliente = None
        if motor.id != chat.REGRAS:
            try:
                if motor.modelo not in clientes:
                    clientes[motor.modelo] = fabrica_cliente(motor.modelo)
                cliente = clientes[motor.modelo]
            except Exception as e:  # pacote ausente, configuração errada
                if visao_financeiro and corpo.motor:
                    raise HTTPException(503, f"Não consegui iniciar o motor {motor.rotulo} ({e}).") from None
                log.warning("não consegui iniciar o motor %s (%s); usando o motor de regras", motor.id, e)
                motor = next(m for m in motores() if m.id == chat.REGRAS)

        base_em_dia()
        decisao = chat.atender(conversa, texto, ferr, motor, cliente)
        with trava_base:
            chat.registrar(decisao, pasta_saida)
        return montar_resposta(decisao, conversa, motor, visao_financeiro, info_base())

    # -------------------------------------------------------- a página

    @app.get("/", include_in_schema=False)
    def pagina():
        return FileResponse(PASTA_STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=PASTA_STATIC), name="static")
    return app


def montar_resposta(
    decisao: dict, conversa: chat.Conversa, motor: chat.Motor, visao_financeiro: bool, base: dict
) -> dict:
    """O que sai da API para quem pede. Tudo já mascarado (nenhum código de barras, conta só com
    o final). Sem a visão do financeiro, nada do que a busca encontrou sai daqui: nem a
    justificativa interna, nem o arquivo, nem o rastro."""
    cartao = chat.cartao(decisao)
    corpo = {
        "acao": decisao["acao"],
        "rotulo": ROTULO_ACAO[decisao["acao"]],
        "resposta": chat.mascarar(decisao["resposta_rascunho"]),
        "cartao": {k: v for k, v in cartao.items() if k != "arquivo"} if cartao else None,
        "encerrada": conversa.encerrada,
        "volta": conversa.voltas,
        "base": base,
    }
    if visao_financeiro:
        r = decisao["rastro"]
        corpo["como_decidi"] = {
            "motor": motor.rotulo,
            "passos": chat.passos(r),
            "justificativa": chat.mascarar(decisao["justificativa"]),
            "arquivo": cartao["arquivo"] if cartao else None,
            "trava_acionada": decisao["trava_acionada"],
            "falha": r.get("falha"),
            "segundos": r.get("segundos"),
            "custo_usd": r.get("custo_usd") or 0.0,
            "versao_base": r.get("versao_base"),
        }
    return corpo


def criar_app_do_ambiente() -> FastAPI:
    """A API configurada pelas variáveis de ambiente (e pelo .env, se houver).

    PASTA_PROCESSADO   base publicada (padrão: data/processado)
    CADASTRO           cadastro, se o registrado no versao.json não existir mais
    PASTA_SAIDA        onde gravar rastros_chat.jsonl e fila_humana.csv (padrão: saida/)
    ANTHROPIC_API_KEY  habilita o motor Claude; fica só no servidor
    MODELO, OLLAMA_HOST  como no modo em lote
    LEDGER_VISAO_FINANCEIRO=1  a API devolve o "Como decidi" e deixa escolher o motor. Decidido
                       por quem inicia o servidor, nunca por quem usa o chat. Em produção viria do
                       perfil no SSO.
    LEDGER_MOTOR       motor de quem pede: regras (padrão), ollama ou claude; indisponível, cai
                       para regras (com aviso no log do servidor)
    """
    from dotenv import load_dotenv

    load_dotenv(Path.cwd() / ".env")
    return criar_app(
        Path(os.getenv("PASTA_PROCESSADO", "data/processado")),
        Path(os.getenv("CADASTRO", "data/base_candidato/centros_de_custo.xlsx")),
        Path(os.getenv("PASTA_SAIDA", "saida")),
        visao_financeiro=os.getenv("LEDGER_VISAO_FINANCEIRO", "").strip() == "1",
        motor_servidor=os.getenv("LEDGER_MOTOR", chat.REGRAS).strip().lower() or chat.REGRAS,
    )
