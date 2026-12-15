"""Ledger em modo conversa: o núcleo do chat, sem nada de interface.

Fica separado da API (api.py) e da página para ser testável sem servidor e sem chave de API.

O chat NÃO tem política própria. Cada volta chama a mesma decisão do modo em lote,
`politica.decidir_por_regras` ou `agente.decidir_com_agente`, com a mesma trava final.
O que fica aqui é só a conversa:
- identidade: vem do login (na demo, a pessoa escolhida na lista do cadastro), nunca do texto
  nem de assinatura; a área é sempre relida do cadastro vigente;
- voltas: se a decisão é pedir_informacao, a resposta da pessoa se junta ao pedido original e
  decide-se de novo, com no máximo MAX_VOLTAS decisões por pedido; depois disso, escala;
- registro: o rastro de cada decisão vai para saida/rastros_chat.jsonl, e os escalados vão
  para saida/fila_humana.csv (os dois ficam fora do git: trazem o texto dos pedidos);
- tela: cartão do envio e "Como decidi", sem conta completa nem código de barras.
"""

import csv
import json
import os
import re
import time
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from uuid import uuid4

from .agente import MAX_PAGAMENTOS_NA_RESPOSTA, _ref, _resumo, decidir_com_agente
from .cadastro import carregar_cadastro
from .ferramentas import Ferramentas
from .normalizacao import ultimos_digitos_conta
from .pedidos import campos_de, extrair_conversa
from .politica import ENVIAR, ESCALAR, PEDIR, decidir_por_regras, resposta_de_escalar
from .resposta import formatar_valor

MAX_CARACTERES = 1000  # tamanho máximo de uma mensagem
MAX_VOLTAS = 3  # decisões por pedido; se a 3ª ainda for pedir_informacao, escala

REGRAS, OLLAMA, CLAUDE = "regras", "ollama", "claude"
MODELO_CLAUDE_PADRAO = "claude-haiku-5-5"
MODELO_OLLAMA_PADRAO = "ollama:qwen2.5"


# ------------------------------------------------------------ base


def abrir_ferramentas(pasta_processado: Path, cadastro_padrao: Path | None = None) -> Ferramentas:
    """Abre a base publicada. O cadastro é o que a versão publicada registrou; se ele não
    existe mais nesse caminho (pasta movida), usa `cadastro_padrao`."""
    pasta = Path(pasta_processado)
    pagamentos = pasta / "pagamentos.parquet"
    if not pagamentos.is_file():
        raise FileNotFoundError(f"base não encontrada em {pasta}: rode scripts/atualizar_base.py")
    try:
        versao = json.loads((pasta / "versao.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        versao = {}
    cadastro = Path(versao["cadastro"]) if versao.get("cadastro") else None
    if cadastro is None or not cadastro.is_file():
        cadastro = Path(cadastro_padrao) if cadastro_padrao else None
    if cadastro is None or not cadastro.is_file():
        raise FileNotFoundError("cadastro (centros_de_custo.xlsx) não encontrado")
    return Ferramentas(carregar_cadastro(cadastro), pagamentos, [])


def solicitantes(ferr: Ferramentas) -> list[dict]:
    """Quem pode entrar no chat: os solicitantes do cadastro vigente (simula o diretório do SSO)."""
    return sorted((s for s in ferr.cad.solicitantes if s.get("email")), key=lambda s: s["nome"])


def rodape(info_base: dict) -> str:
    """'Base atualizada em … · pagamentos até …', lido do versao.json."""
    if not info_base:
        return "Versão da base desconhecida (sem versao.json)."
    atualizada = info_base.get("atualizada_em") or ""
    try:
        atualizada = datetime.fromisoformat(atualizada).strftime("%d/%m/%Y %H:%M")
    except ValueError:
        pass
    ate = info_base.get("pagamentos_ate") or ""
    try:
        ate = date.fromisoformat(ate).strftime("%d/%m/%Y")
    except ValueError:
        pass
    return f"Base atualizada em {atualizada or '?'} · pagamentos até {ate or '?'}"


# ------------------------------------------------------------ motores


@dataclass
class Motor:
    id: str
    rotulo: str
    disponivel: bool
    aviso: str = ""  # por que não está disponível
    modelo: str | None = None  # nome para llm.criar_cliente


def ollama_no_ar(host: str, espera: float = 1.5) -> tuple[bool, str]:
    """O Ollama está instalado e respondendo? Nunca levanta exceção."""
    try:
        import ollama  # noqa: F401  (dependência opcional)
    except ImportError:
        return False, "o pacote 'ollama' não está instalado (pip install -e .[local])"
    try:
        with urllib.request.urlopen(host.rstrip("/") + "/api/tags", timeout=espera):
            pass
    except (OSError, ValueError):
        return False, f"o Ollama não está respondendo em {host} (rode 'ollama serve')"
    return True, ""


def motores(ambiente: dict | None = None, checar_ollama=ollama_no_ar) -> list[Motor]:
    """Os três motores e se cada um pode ser usado agora. Regras sempre funciona."""
    amb = os.environ if ambiente is None else ambiente
    modelo = amb.get("MODELO", "")
    claude = modelo if modelo.startswith("claude-") else MODELO_CLAUDE_PADRAO
    local = modelo if modelo.startswith("ollama:") else MODELO_OLLAMA_PADRAO
    ok_local, aviso_local = checar_ollama(amb.get("OLLAMA_HOST", "http://localhost:11434"))
    tem_chave = bool(amb.get("ANTHROPIC_API_KEY", "").strip())
    return [
        Motor(REGRAS, "Regras (sem IA)", True),
        Motor(OLLAMA, f"Local · Ollama ({local.removeprefix('ollama:')})", ok_local, aviso_local, local),
        Motor(
            CLAUDE,
            f"Claude ({claude})",
            tem_chave,
            "" if tem_chave else "sem ANTHROPIC_API_KEY no servidor",
            claude,
        ),
    ]


def motor_padrao(lista: list[Motor]) -> Motor:
    """Claude se houver chave; senão, regras (funciona sem chave e sem internet)."""
    claude = next(m for m in lista if m.id == CLAUDE)
    return claude if claude.disponivel else next(m for m in lista if m.id == REGRAS)


# ------------------------------------------------------------ conversa


class MensagemInvalida(ValueError):
    """Mensagem vazia ou longa demais: não vai para a decisão."""


def validar_mensagem(texto: str) -> str:
    texto = (texto or "").strip()
    if not texto:
        raise MensagemInvalida("Escreva o pedido antes de enviar.")
    if len(texto) > MAX_CARACTERES:
        raise MensagemInvalida(f"Mensagem longa demais ({len(texto)} caracteres; máximo {MAX_CARACTERES}).")
    return texto


@dataclass
class Conversa:
    """Um pedido em atendimento. A identidade vem do login: só o e-mail é guardado; nome e
    área são procurados no cadastro vigente a cada decisão."""

    email: str
    id_pedido: str = field(default_factory=lambda: f"CHAT-{uuid4().hex[:8].upper()}")
    mensagens: list[str] = field(default_factory=list)
    voltas: int = 0
    encerrada: bool = False

    def texto(self) -> str:
        """O pedido original e as respostas da pessoa num texto só, para o modelo e o rastro.
        Os campos NUNCA são extraídos deste texto (o rótulo vazaria para o nome do fornecedor):
        a extração lê cada mensagem sozinha (pedidos.extrair_conversa)."""
        partes = self.mensagens[:1] + [f"Complemento: {m}" for m in self.mensagens[1:]]
        return "\n".join(partes)


def montar_pedido(conversa: Conversa, agora: datetime | None = None) -> dict:
    """O pedido no mesmo formato do lote (pedidos.ler_pedidos), com os campos extraídos de cada
    mensagem separadamente (`partes`)."""
    return {
        "id_pedido": conversa.id_pedido,
        "canal": "chat",
        "data_hora": agora or datetime.now().replace(microsecond=0),
        "solicitante": None,  # preenchido pelo cadastro na decisão
        "email": conversa.email,
        "texto": conversa.texto(),
        "partes": list(conversa.mensagens),
        **extrair_conversa(conversa.mensagens),
    }


def atender(
    conversa: Conversa,
    mensagem: str,
    ferr: Ferramentas,
    motor: Motor,
    cliente=None,
    agora: datetime | None = None,
) -> dict:
    """Uma volta: junta a mensagem ao pedido e decide com o motor escolhido.

    Devolve a decisão do núcleo (mesmo formato do lote) com `rastro`. A conversa é encerrada
    quando a decisão é escalar (vai para a fila humana) ou quando chega a MAX_VOLTAS decisões.
    Depois de um enviar ela continua aberta, para a pessoa corrigir ("não, foi pix"): a mensagem
    nova entra no mesmo pedido e tudo é decidido e verificado de novo.
    """
    if conversa.encerrada:
        raise RuntimeError("conversa encerrada: comece outra")
    conversa.mensagens.append(validar_mensagem(mensagem))
    pedido = montar_pedido(conversa, agora)
    ferr.pedidos[pedido["id_pedido"]] = pedido  # o mesmo caminho do lote: e-mail -> cadastro
    try:
        solicitante = ferr.consultar_solicitante(pedido["id_pedido"])
        pedido["solicitante"] = solicitante["nome"] if solicitante else None
        if motor.id == REGRAS:
            decisao = _decidir_por_regras(pedido, ferr)
        else:
            decisao = decidir_com_agente(pedido, ferr, cliente)
            decisao["rastro"]["motor"] = motor.id
    finally:
        ferr.pedidos.pop(pedido["id_pedido"], None)

    conversa.voltas += 1
    if decisao["acao"] == PEDIR and conversa.voltas >= MAX_VOLTAS:
        decisao = _escalar_por_limite(decisao, pedido, solicitante, ferr)
    conversa.encerrada = decisao["acao"] == ESCALAR or conversa.voltas >= MAX_VOLTAS

    r = decisao["rastro"]
    r.update(
        volta=conversa.voltas,
        canal="chat",
        data_hora=pedido["data_hora"].isoformat(),
        solicitante=solicitante["nome"] if solicitante else None,
        area=solicitante["area"] if solicitante else None,
        texto=pedido["texto"],
    )
    r["decisao_final"] = {
        k: decisao[k]
        for k in ("acao", "protocolo", "arquivo", "justificativa", "resposta_rascunho", "trava_acionada")
    }
    return decisao


def _escalar_por_limite(decisao: dict, pedido: dict, solicitante: dict | None, ferr: Ferramentas) -> dict:
    """Limite de voltas da conversa: em vez de perguntar de novo, passa para o financeiro.
    O motivo "limite de voltas" é público: não depende do que a busca encontrou."""
    return {
        **decisao,
        "acao": ESCALAR,
        "protocolo": "",
        "arquivo": "",
        "pagamento": None,
        "justificativa": (
            f"Limite de {MAX_VOLTAS} voltas sem identificar o pagamento. "
            f"Última análise: {decisao['justificativa']}"
        ),
        "resposta_rascunho": resposta_de_escalar(pedido, solicitante, ferr, motivo="limite_voltas"),
    }


# ------------------------------------------------------------ decisor por regras, com rastro


class _Gravador:
    """Embrulha as Ferramentas e anota cada chamada no mesmo formato do rastro do agente.
    Só observa: devolve exatamente o que a ferramenta devolveu e não muda nenhuma regra."""

    def __init__(self, ferr: Ferramentas):
        self._ferr = ferr
        self.chamadas: list[dict] = []

    def __getattr__(self, nome):  # cad, info_base, conferir_versao... vão direto
        return getattr(self._ferr, nome)

    def anotar(self, ferramenta: str, argumentos: dict, resposta) -> None:
        self.chamadas.append(
            {
                "turno": None,
                "ferramenta": ferramenta,
                "argumentos": argumentos,
                "resposta": resposta,
                "erro": False,
            }
        )

    def consultar_solicitante(self, id_pedido):
        s = self._ferr.consultar_solicitante(id_pedido)
        resposta = (
            {"cadastrado": True, "nome": s["nome"], "area": s["area"]} if s else {"cadastrado": False}
        )
        # no decisor por regras, a 2ª consulta é sempre a trava final relendo o cadastro
        ja_consultou = any(c["ferramenta"] == "consultar_solicitante" for c in self.chamadas)
        self.anotar(
            "consultar_solicitante (trava final)" if ja_consultou else "consultar_solicitante", {}, resposta
        )
        return s

    def identificar_fornecedor(self, nome_citado, so_cadastro=False):
        r = self._ferr.identificar_fornecedor(nome_citado, so_cadastro)
        if so_cadastro:  # consulta do texto ao solicitante (só o cadastro, nunca os pagamentos)
            self.anotar("identificar_fornecedor (texto da resposta)", {"nome_citado": nome_citado,
                                                                        "so_cadastro": True}, r)
        else:
            self.anotar("identificar_fornecedor", {"nome_citado": nome_citado}, r)
        return r

    def buscar_pagamentos(self, cnpj=None, **filtros):
        achados = self._ferr.buscar_pagamentos(cnpj, **filtros)
        argumentos = {
            k: (v.isoformat() if isinstance(v, date) else v)
            for k, v in {"cnpj": cnpj, **filtros}.items()
            if v not in (None, False)
        }
        resumos = [_resumo(_ref(p), p) for p in achados[:MAX_PAGAMENTOS_NA_RESPOSTA]]
        self.anotar("buscar_pagamentos", argumentos, {"total": len(achados), "pagamentos": resumos})
        return achados

    def checar_permissao(self, area, pagamento):
        p = self._ferr.checar_permissao(area, pagamento)
        ref = _ref(pagamento)
        self.anotar(
            "checar_permissao", {"refs": [ref]}, {ref: {"permitido": p["permitido"], "motivo": p["motivo"]}}
        )
        return p


def _decidir_por_regras(pedido: dict, ferr: Ferramentas) -> dict:
    inicio = time.perf_counter()
    gravador = _Gravador(ferr)
    campos = {k: (v.isoformat() if isinstance(v, date) else v) for k, v in campos_de(pedido).items()}
    gravador.anotar("extrair_campos", {}, campos)
    decisao = decidir_por_regras(pedido, gravador)
    decisao["rastro"] = {
        "id_pedido": pedido["id_pedido"],
        "motor": REGRAS,
        "modelo": None,
        "versao_base": ferr.versao_base,
        "chamadas": gravador.chamadas,
        "falha": None,
        "tokens": None,
        "custo_usd": 0.0,
        "segundos": round(time.perf_counter() - inicio, 2),
    }
    return decisao


# ------------------------------------------------------------ registro


COLUNAS_FILA = ["data_hora", "id_pedido", "solicitante", "area", "texto", "motivo", "motor", "rastro"]


def registrar(decisao: dict, pasta_saida: Path) -> None:
    """Grava o rastro; se escalou, põe o pedido na fila do financeiro com o motivo e o rastro."""
    pasta = Path(pasta_saida)
    pasta.mkdir(parents=True, exist_ok=True)
    rastro = decisao["rastro"]
    linha = json.dumps(rastro, ensure_ascii=False, default=str)
    with open(pasta / "rastros_chat.jsonl", "a", encoding="utf-8") as f:
        f.write(linha + "\n")
    if decisao["acao"] != ESCALAR:
        return
    fila = pasta / "fila_humana.csv"
    novo = not fila.exists()
    with open(fila, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, COLUNAS_FILA)
        if novo:
            w.writeheader()
        w.writerow(
            {
                "data_hora": rastro["data_hora"],
                "id_pedido": rastro["id_pedido"],
                "solicitante": rastro["solicitante"],
                "area": rastro["area"],
                "texto": rastro["texto"],
                "motivo": decisao["justificativa"],
                "motor": rastro["motor"],
                "rastro": linha,
            }
        )


# ------------------------------------------------------------ o que aparece na tela


_NUMERO_LONGO = re.compile(r"\d(?:[\s.\-/]?\d){19,}")  # 20+ dígitos: código de barras


def mascarar(texto: str) -> str:
    """Última proteção da tela: nenhuma sequência com cara de código de barras aparece."""
    return _NUMERO_LONGO.sub("[número oculto]", texto or "")


def cartao(decisao: dict) -> dict | None:
    """Dados do cartão de envio. Da conta, só os 4 últimos dígitos; nunca o código de barras."""
    pag = decisao.get("pagamento")
    if decisao["acao"] != ENVIAR or not pag:
        return None
    if pag.get("codigo_barras") or pag.get("forma") == "BOLETO":
        destino = "boleto"
    else:
        final = ultimos_digitos_conta(pag.get("conta_destino"))
        destino = f"final {final}" if final else "não informada"
    return {
        "protocolo": pag["protocolo"],
        "fornecedor": pag.get("nome_cadastro") or pag.get("favorecido") or "",
        "data": pag["data"].strftime("%d/%m/%Y") if pag.get("data") else "",
        "valor": formatar_valor(pag["valor"]) if pag.get("valor") is not None else "",
        "conta": destino,
        "arquivo": decisao["arquivo"],
    }


def passos(rastro: dict) -> list[dict]:
    """As ferramentas chamadas, em ordem, com argumentos e um resumo do resultado."""
    return [
        {
            "n": i,
            "ferramenta": c["ferramenta"],
            "argumentos": mascarar(json.dumps(c["argumentos"], ensure_ascii=False, default=str)),
            "resumo": mascarar(resumir(c["ferramenta"], c["resposta"], c["erro"])),
        }
        for i, c in enumerate(rastro.get("chamadas", []), 1)
    ]


def resumir(ferramenta: str, resposta, erro: bool = False) -> str:
    if erro:
        return f"erro: {resposta.get('erro')}"
    if ferramenta.startswith("consultar_solicitante"):
        if not resposta.get("cadastrado"):
            return "fora do cadastro"
        return f"{resposta['nome']} · área {resposta['area']} (do cadastro)"
    if ferramenta == "extrair_campos":
        nomes = (
            "fornecedor_citado",
            "data",
            "mes",
            "valor_exato",
            "valor_aproximado",
            "forma",
            "folha",
            "referencia_relativa",
        )
        lidos = [f"{k}={resposta[k]}" for k in nomes if resposta.get(k) not in (None, False)]
        return ", ".join(lidos) or "nada lido por regras"
    if ferramenta.startswith("identificar_fornecedor"):
        cands = resposta.get("candidatos") or []
        nome = f": {cands[0]['nome']} ({cands[0]['cnpj']})" if cands else ""
        return f"confiança {resposta.get('confianca')}{nome} · {resposta.get('metodo')}"
    if ferramenta == "buscar_pagamentos":
        pags = resposta.get("pagamentos") or []
        lista = ", ".join(
            f"{p['ref']} ({p['data']}, {p['valor_formatado']}, {p['centro_custo'] or 'sem CC'}"
            f"{'' if p['confiavel'] else ', não confiável'})"
            for p in pags
        )
        return f"{resposta.get('total', 0)} pagamento(s)" + (f": {lista}" if lista else "")
    if ferramenta == "checar_permissao":
        return "; ".join(
            f"{ref}: {'permitido' if v.get('permitido') else 'negado'} ({v.get('motivo') or v.get('erro')})"
            for ref, v in resposta.items()
        )
    if ferramenta == "registrar_decisao":
        return "decisão registrada"
    return json.dumps(resposta, ensure_ascii=False, default=str)[:200]
