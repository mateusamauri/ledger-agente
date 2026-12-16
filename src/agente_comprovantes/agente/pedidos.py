"""Pedidos de comprovante: leitura dos três canais e extração de campos por regras.

1. `ler_pedidos` junta CSV, Slack e e-mail num formato único:
   id_pedido, canal, data_hora, solicitante, area, texto.
   A área vem SEMPRE do cadastro (aba solicitantes), nunca do texto.
2. `extrair` lê o texto com regras e devolve: fornecedor citado, data, mês, valor exato,
   valor aproximado, forma, folha, referência relativa ("ontem"), protocolo citado
   ("PAG-2026-000123") e se o pedido é de vários comprovantes de uma vez.
   Cada regra "consome" o trecho que leu. O que sobrar com número, nome de mês ou palavra
   com maiúscula desconhecida indica que as regras não entenderam tudo: o pedido vai para
   o modelo de linguagem (`lido_por_regras = False`, com os motivos).

Esta etapa só extrai o nome citado. Decidir a qual fornecedor do cadastro ele corresponde
(ou se não corresponde a nenhum) é trabalho de identificar_fornecedor, nas ferramentas.
"""

import csv
import email
import json
import re
from datetime import date, datetime, timedelta, timezone
from email import policy
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

from ..tratamento.cadastro import Cadastro
from ..tratamento.normalizacao import MESES, chave_nome

ANO = 2026
FUSO_BRASILIA = timezone(timedelta(hours=-3))  # sem horário de verão desde 2019

MESES_EXTENSO = {
    "janeiro": 1, "fevereiro": 2, "março": 3, "marco": 3, "abril": 4, "maio": 5, "junho": 6,
    "julho": 7, "agosto": 8, "setembro": 9, "outubro": 10, "novembro": 11, "dezembro": 12,
}
_MES = "|".join(MESES_EXTENSO)


# Números por extenso, para valores como "quarenta e dois mil" (até 999 mil).
UNIDADES_EXTENSO = {
    "um": 1, "uma": 1, "dois": 2, "duas": 2, "três": 3, "tres": 3, "quatro": 4, "cinco": 5, "seis": 6,
    "sete": 7, "oito": 8, "nove": 9, "dez": 10, "onze": 11, "doze": 12, "treze": 13, "catorze": 14,
    "quatorze": 14, "quinze": 15, "dezesseis": 16, "dezessete": 17, "dezoito": 18, "dezenove": 19,
    "vinte": 20, "trinta": 30, "quarenta": 40, "cinquenta": 50, "sessenta": 60, "setenta": 70,
    "oitenta": 80, "noventa": 90, "cem": 100, "cento": 100, "duzentos": 200, "trezentos": 300,
    "quatrocentos": 400, "quinhentos": 500, "seiscentos": 600, "setecentos": 700, "oitocentos": 800,
    "novecentos": 900,
}
_PALAVRA_NUMERO = "|".join(sorted(UNIDADES_EXTENSO, key=len, reverse=True))
_EXTENSO = rf"(?:{_PALAVRA_NUMERO})(?:\s+e\s+(?:{_PALAVRA_NUMERO}))*"


def _numero_por_extenso(texto: str) -> int:
    """'quarenta e dois' -> 42; 'cento e vinte' -> 120."""
    return sum(UNIDADES_EXTENSO[p] for p in re.split(r"\s+e\s+", texto.lower().strip()))


# =============================================================== 1. leitura dos canais

def ler_pedidos(pasta_pedidos: Path, cad: Cadastro) -> list[dict]:
    """Lê os 8.000 pedidos dos três canais, já com solicitante e área do cadastro."""
    pasta = Path(pasta_pedidos)
    por_email = {s["email"].lower(): s for s in cad.solicitantes}
    por_slack = {s["id_slack"]: s for s in cad.solicitantes}
    pedidos = []

    with open(pasta / "pedidos.csv", encoding="utf-8", newline="") as f:
        for linha in csv.DictReader(f):
            pedidos.append(_pedido(linha["id_pedido"], "csv",
                                   datetime.strptime(linha["data_hora"], "%Y-%m-%d %H:%M"),
                                   por_email.get(linha["email"].lower()), linha["texto"],
                                   linha["solicitante"], {"area_informada": linha["area"]}))

    with open(pasta / "slack_export.json", encoding="utf-8") as f:
        for msg in json.load(f)["messages"]:
            quando = datetime.fromtimestamp(float(msg["ts"]), FUSO_BRASILIA).replace(tzinfo=None)
            pedidos.append(_pedido(msg["pedido_id"], "slack", quando, por_slack.get(msg["user"]),
                                   msg["text"], msg.get("user_name"), {}))

    for caminho in sorted((pasta / "emails").glob("*.eml")):
        pedidos.append(_ler_email(caminho, por_email))

    return sorted(pedidos, key=lambda p: p["id_pedido"])


def _ler_email(caminho: Path, por_email: dict) -> dict:
    msg = email.message_from_bytes(caminho.read_bytes(), policy=policy.default)
    nome, endereco = parseaddr(msg["From"])
    quando = parsedate_to_datetime(msg["Date"]).astimezone(FUSO_BRASILIA).replace(tzinfo=None)
    # Corpo: "Olá, time financeiro," / mensagem / "Obrigado,\nNome\nÁrea"
    paragrafos = [p.strip() for p in re.split(r"\n\s*\n", msg.get_body(("plain",)).get_content().strip())]
    saudacao = re.compile(r"^(olá|oi|bom dia|boa tarde)\b.*,$", re.IGNORECASE)
    if len(paragrafos) > 1 and saudacao.match(paragrafos[0]):
        paragrafos = paragrafos[1:]
    assinatura = paragrafos[-1].splitlines() if len(paragrafos) > 1 else []
    if assinatura and re.match(r"^(obrigad[oa]|att|abraços?|atenciosamente)", assinatura[0], re.I):
        paragrafos = paragrafos[:-1]
    extra = {"area_informada": assinatura[-1].strip() if len(assinatura) >= 3 else None,
             "assunto": msg["Subject"]}
    id_pedido = caminho.stem.upper()
    return _pedido(id_pedido, "email", quando, por_email.get(endereco.lower()),
                   " ".join(paragrafos), nome, extra)


def _pedido(id_pedido, canal, data_hora, solicitante: dict | None, texto, nome_informado, extra) -> dict:
    return {
        "id_pedido": id_pedido,
        "canal": canal,
        "data_hora": data_hora,
        "solicitante": solicitante["nome"] if solicitante else nome_informado,
        "email": solicitante["email"] if solicitante else None,
        "area": solicitante["area"] if solicitante else None,   # sempre do cadastro
        "solicitante_no_cadastro": solicitante is not None,
        "texto": re.sub(r"\s+", " ", texto).strip(),
        **extra,
    }


# =============================================================== 2. extração por regras

# Valor no formato brasileiro, com ou sem R$: 1.170,99 | R$ 2.225,38 | 1.292.830,71
_VALOR = r"(?:R\$\s*)?\d{1,3}(?:\.\d{3})*,\d{2}\b"
# Nome: palavras com maiúscula (ou '&'), podendo ter 'e/de/da/do' no meio, nunca no fim.
_PALAVRA = r"(?:[A-ZÁÂÃÉÊÍÓÔÚÇ][\wÀ-ÿ.'-]*|&)"
_NOME = rf"{_PALAVRA}(?:\s+(?:(?:e|de|da|do|dos|das)\s+)?{_PALAVRA})*"
# Como o fornecedor é citado: "para a X", "pra X", "da X", "referente à X", "do fornecedor X"...
_ANTES_DO_NOME = (r"\b(?:do fornecedor|da fornecedora|referente [àa]|para (?:a|o)|pra (?:a|o)"
                  r"|para|pra|da|do)\s+")

# Palavras com maiúscula que fazem parte das frases-modelo (não são nome de fornecedor).
PALAVRAS_DA_FRASE = {
    "OI", "OLA", "BOM", "BOA", "DIA", "TARDE", "PODEM", "PRECISO", "QUAL", "FOI", "O", "VALOR",
    "PESSOAL", "TIME", "R", "CONSEGUE", "OBRIGADO", "OBRIGADA", "POR", "FAVOR", "URGENTE",
}


def extrair(texto: str) -> dict:
    """Extrai os campos do pedido. Cada regra apaga o trecho que leu de `resto`."""
    resto = texto
    achados = {
        "fornecedor_citado": None, "data": None, "data_texto": None, "mes": None,
        "valor_exato": None, "valor_aproximado": None, "valor_aproximado_tolerancia": None,
        "forma": None, "folha": False,
        "referencia_relativa": None, "protocolo": None, "varios_comprovantes": False,
    }
    motivos = []

    def consumir(m: re.Match) -> None:
        nonlocal resto
        resto = resto[: m.start()] + " " * (m.end() - m.start()) + resto[m.end():]

    # Protocolo citado: "PAG-2026-000123" (aceita espaço no lugar do hífen e minúsculas).
    if m := re.search(r"\bPAG[-\s]?(\d{4})[-\s]?(\d{6})\b", resto, re.IGNORECASE):
        achados["protocolo"] = f"PAG-{m[1]}-{m[2]}"
        consumir(m)

    # Vários comprovantes de uma vez: "todos os comprovantes", "os comprovantes de setembro",
    # "o da Praça ... e também o da NuvemBR". Só sinaliza (nada é consumido): o Ledger atende um
    # por pedido e pergunta qual.
    varios = r"\bcomprovantes\b|\btod[oa]s\s+[oa]s\b|\btamb[ée]m\s+[oa]s?\s+(?:comprovantes?\s+)?d[oa]s?\b"
    if re.search(varios, resto, re.IGNORECASE):
        achados["varios_comprovantes"] = True

    # Folha: "folha de outubro" ou "folha de pagamento de 10/2026" (mês de referência, não data).
    folha_com_mes = rf"\bfolha(?: de pagamento)?(?: de| referente a)?\s+(?:(\d{{1,2}})/(\d{{4}})|({_MES}))\b"
    if m := re.search(folha_com_mes, resto, re.IGNORECASE):
        achados["folha"] = True
        achados["mes"] = int(m[1]) if m[1] else MESES_EXTENSO[m[3].lower()]
        consumir(m)
    elif m := re.search(r"\bfolha\b", resto, re.IGNORECASE):
        achados["folha"] = True
        consumir(m)
        motivos.append("folha_sem_mes")

    # Valor aproximado: "cerca de R$ 8,2 mil", "uns R$ 3,9 mil", "uns quarenta e dois mil e pouco".
    # Guardado à parte do exato.
    if m := re.search(rf"(?:\b(?:cerca de|uns|umas|aproximadamente|por volta de|em torno de)\s+)?"
                      rf"(?:R\$\s*)?(\d+(?:,\d+)?|{_EXTENSO})\s*mil\b(\s+e\s+pouco)?", resto, re.IGNORECASE):
        if m[1][0].isdigit():
            milhares = float(m[1].replace(",", "."))
            casas = len(m[1].split(",")[1]) if "," in m[1] else 0
        else:
            milhares, casas = _numero_por_extenso(m[1]), 0
        # Tolerância = meia unidade da última casa escrita: "8,2 mil" -> ±50; "8 mil" -> ±500.
        meia = 500 / 10**casas
        # "e pouco": entre o número dito e a unidade seguinte ("18 mil e pouco" = 18.000 a 19.000)
        achados["valor_aproximado"] = round(milhares * 1000 + (meia if m[2] else 0), 2)
        achados["valor_aproximado_tolerancia"] = meia
        consumir(m)

    # Datas (todas de 2026): ISO, DD/MM[/AAAA] e "7 de maio".
    for padrao, montar in (
        (r"\b(\d{4})-(\d{2})-(\d{2})\b", lambda m: (int(m[1]), int(m[2]), int(m[3]))),
        (r"\b(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?\b(?!/)",
         lambda m: (_ano(m[3]), int(m[2]), int(m[1]))),
        (rf"\b(\d{{1,2}}) de ({_MES})\b", lambda m: (ANO, MESES_EXTENSO[m[2].lower()], int(m[1]))),
    ):
        if achados["data_texto"] is None and (m := re.search(padrao, resto, re.IGNORECASE)):
            achados["data_texto"] = m[0]
            try:
                achados["data"] = date(*montar(m))
                achados["mes"] = achados["data"].month
            except ValueError:
                motivos.append("data_impossivel")
            consumir(m)

    # Valor exato.
    if m := re.search(_VALOR, resto):
        achados["valor_exato"] = float(m[0].replace("R$", "").strip().replace(".", "").replace(",", "."))
        consumir(m)

    # Mês sem dia: "referente a julho", "de julho", "Foi em outubro".
    if m := re.search(rf"\b(?:referente a|de|em|no mês de)\s+({_MES})\b", resto, re.IGNORECASE):
        mes = MESES_EXTENSO[m[1].lower()]
        if achados["mes"] not in (None, mes):
            motivos.append("mes_conflitante")
        achados["mes"] = mes
        consumir(m)

    # Forma de pagamento: "comprovante do pix", "do ted", "do boleto".
    if m := re.search(r"\b(pix|ted|boleto)\b", resto, re.IGNORECASE):
        achados["forma"] = {"PIX": "PIX", "TED": "TED", "BOLETO": "BOLETO"}[m[1].upper()]
        consumir(m)

    # Referência relativa: não vira data (os pedidos são de novembro e não há pagamento nele).
    if m := re.search(r"\b(anteontem|ontem|hoje|semana passada|mês passado)\b", resto, re.IGNORECASE):
        achados["referencia_relativa"] = m[1].lower()
        consumir(m)

    # Critérios de escolha ("o mais recente", "o maior", "o penúltimo"...) não são lidos aqui:
    # interpretá-los é papel do agente com IA. As regras ficam só com data, valor e forma.

    # Fornecedor citado: primeira âncora seguida de um nome com maiúscula.
    if not achados["folha"]:
        for m in re.finditer(_ANTES_DO_NOME + rf"(?P<nome>{_NOME})", resto):
            nome = _limpar_nome(m["nome"])
            if nome and chave_nome(nome).split()[0] not in PALAVRAS_DA_FRASE:
                achados["fornecedor_citado"] = nome
                consumir(m)
                break
        else:
            if not achados["protocolo"]:  # com o protocolo, o fornecedor não faz falta
                motivos.append("sem_fornecedor")

    motivos += _sobras(resto)
    achados["motivos_nao_lido"] = motivos
    achados["lido_por_regras"] = not motivos
    return achados


def _ano(texto: str | None) -> int:
    if not texto:
        return ANO
    return 2000 + int(texto) if len(texto) == 2 else int(texto)


def _limpar_nome(nome: str) -> str | None:
    nome = nome.strip()
    if nome.endswith(".") and not nome.endswith("S.A."):
        nome = nome[:-1]  # ponto final da frase, não do nome
    return nome or None


def _sobras(resto: str) -> list[str]:
    """O que as regras deixaram sem ler e que pode ser informação."""
    motivos = []
    if re.search(r"\d", resto):
        motivos.append("numero_nao_interpretado")
    if re.search(rf"\b({_MES}|{'|'.join(MESES)})\b", resto, re.IGNORECASE):
        motivos.append("mes_nao_interpretado")
    palavras = re.findall(r"\b[A-ZÁÂÃÉÊÍÓÔÚÇ][\wÀ-ÿ]*", resto)
    if [p for p in palavras if chave_nome(p) not in PALAVRAS_DA_FRASE]:
        motivos.append("nome_nao_interpretado")
    return motivos


# campos que uma resposta da pessoa pode trazer e que valem mais que os do pedido original
_COMPLEMENTAVEIS = (
    "data", "data_texto", "mes", "valor_exato", "valor_aproximado", "valor_aproximado_tolerancia",
    "forma", "referencia_relativa", "protocolo",
)


def extrair_conversa(partes: list[str]) -> dict:
    """Campos de um pedido feito em várias mensagens (o pedido original e as respostas da pessoa
    às perguntas do Ledger). Cada mensagem é lida SOZINHA: nada de juntar os textos antes, senão
    um rótulo ou a quebra de linha entre eles vira parte do nome do fornecedor.

    O original dá a base; cada resposta acrescenta o que trouxer (data, valor, forma...), e a
    resposta mais nova substitui o campo correspondente: "não, foi pix" troca a forma; "não, era
    o de julho" troca o mês e apaga a data antiga; um valor exato apaga o aproximado e vice-versa.
    O fornecedor só vem de uma resposta se o original não citou nenhum.
    """
    campos = extrair(partes[0]) if partes else extrair("")
    for parte in partes[1:]:
        novo = extrair(parte)
        # o Ledger perguntou qual comprovante: a resposta escolhe um, a não ser que peça vários de novo
        campos["varios_comprovantes"] = novo["varios_comprovantes"]
        if novo["mes"] and not novo["data"]:  # só o mês: a data dita antes deixa de valer
            campos["data"] = campos["data_texto"] = None
        if novo["valor_exato"] is not None:
            campos["valor_aproximado"] = campos["valor_aproximado_tolerancia"] = None
        if novo["valor_aproximado"] is not None:
            campos["valor_exato"] = None
        for k in _COMPLEMENTAVEIS:
            if novo[k] not in (None, False):
                campos[k] = novo[k]
        if novo["data"]:  # uma data dita depois manda no mês
            campos["mes"] = novo["data"].month
        if novo["folha"]:
            campos["folha"] = True
        if not campos["fornecedor_citado"] and novo["fornecedor_citado"]:
            campos["fornecedor_citado"] = novo["fornecedor_citado"]
        campos["motivos_nao_lido"] = [m for m in campos["motivos_nao_lido"] if m != "sem_fornecedor"] + [
            m for m in novo["motivos_nao_lido"] if m != "sem_fornecedor"
        ]
        if not campos["fornecedor_citado"] and not campos["folha"]:
            campos["motivos_nao_lido"].append("sem_fornecedor")
        campos["lido_por_regras"] = not campos["motivos_nao_lido"]
    return campos


def campos_de(pedido: dict) -> dict:
    """Os campos lidos do pedido: por mensagem, se ele veio de uma conversa (`partes`), ou do texto."""
    if pedido.get("partes"):
        return extrair_conversa(pedido["partes"])
    return extrair(pedido.get("texto") or "")


def ler_e_extrair(pasta_pedidos: Path, cad: Cadastro) -> list[dict]:
    """Os 8.000 pedidos, cada um com os campos extraídos."""
    return [{**p, **extrair(p["texto"])} for p in ler_pedidos(pasta_pedidos, cad)]
