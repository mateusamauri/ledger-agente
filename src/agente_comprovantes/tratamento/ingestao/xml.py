"""Leitor tolerante dos XML de comprovantes (layouts v1 <pagamento> e v2 <Registro>).

Em vez de ler o arquivo inteiro de uma vez (um único erro derrubaria tudo), o texto é
cortado em blocos, um por registro, e cada bloco é lido sozinho:
1. tenta ler o bloco como está;
2. se falhar, escapa '&' soltos e tenta de novo;
3. se ainda falhar, fecha tags folha sem fechamento (ex.: <CC>CC-RH-01<Conta .../>).
Bloco sem a tag de fechamento do registro (arquivo cortado no meio) é descartado e contado.
"""

import bisect
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .comum import Leitura, decodificar, novo_registro

_INICIO = re.compile(r"<(pagamento|Registro)(?=[\s>/])")
_AMP_SOLTO = re.compile(r"&(?!amp;|lt;|gt;|quot;|apos;|#\d+;|#x[0-9a-fA-F]+;)")
_FOLHAS = ("protocolo|dataPagamento|valor|tipo|nome|cnpj|centroCusto|descricao|autenticacao"
           "|codigoBarras|Fav|CC|CodBarras|Obs")
# <tag ...>texto seguido de '<' que não é o fechamento dessa tag -> insere o fechamento.
_TAG_ABERTA = re.compile(rf"(<({_FOLHAS})(?:\s[^<>]*)?>)([^<]*)(?=<(?!/\2>))")


def ler_xml(caminho: Path) -> Leitura:
    leitura = Leitura()
    texto, encoding = decodificar(caminho.read_bytes())
    leitura.ocorrencias[f"encoding_{encoding}"] += 1
    declarado = re.search(r'encoding="([^"]+)"', texto[:200])
    if declarado and declarado.group(1).upper() not in ("UTF-8", encoding.upper()):
        leitura.ocorrencias["encoding_declarado_divergente"] += 1

    quebras = [m.start() for m in re.finditer("\n", texto)]
    inicios = [m.start() for m in _INICIO.finditer(texto)]
    for i, inicio in enumerate(inicios):
        fim_trecho = inicios[i + 1] if i + 1 < len(inicios) else len(texto)
        trecho = texto[inicio:fim_trecho]
        layout = "v1" if trecho.startswith("<pagamento") else "v2"
        fecho = "</pagamento>" if layout == "v1" else "</Registro>"
        pos = trecho.find(fecho)
        if pos < 0:
            leitura.ocorrencias["bloco_incompleto_descartado"] += 1
            continue
        bloco = trecho[: pos + len(fecho)]
        linha = bisect.bisect_left(quebras, inicio) + 1

        elemento, correcoes = _ler_bloco(bloco, leitura)
        if elemento is None:
            leitura.ocorrencias["bloco_ilegivel"] += 1
            leitura.registros.append(novo_registro(
                caminho.name, f"xml_{layout}", linha, {}, marcas=["registro_ilegivel"]))
            continue
        brutos = _campos_v1(elemento) if layout == "v1" else _campos_v2(elemento)
        marcas = ["xml_reparado"] if correcoes else []
        leitura.registros.append(
            novo_registro(caminho.name, f"xml_{layout}", linha, brutos, marcas=marcas,
                          correcoes=correcoes))
    return leitura


def _ler_bloco(bloco: str, leitura: Leitura) -> tuple[ET.Element | None, list[str]]:
    correcoes = []
    try:
        return ET.fromstring(bloco), correcoes
    except ET.ParseError:
        pass
    if _AMP_SOLTO.search(bloco):
        bloco = _AMP_SOLTO.sub("&amp;", bloco)
        correcoes.append("XML: '&' sem escape")
        leitura.ocorrencias["reparo_amp_sem_escape"] += 1
        try:
            return ET.fromstring(bloco), correcoes
        except ET.ParseError:
            pass
    tags = sorted({m.group(2) for m in _TAG_ABERTA.finditer(bloco)})
    if tags:
        bloco = _TAG_ABERTA.sub(r"\1\3</\2>", bloco)
        for tag in tags:
            correcoes.append(f"XML: tag <{tag}> sem fechamento")
            leitura.ocorrencias[f"reparo_tag_sem_fechamento_{tag}"] += 1
        try:
            return ET.fromstring(bloco), correcoes
        except ET.ParseError:
            pass
    return None, correcoes


def _texto(el: ET.Element | None) -> str | None:
    return el.text.strip() if el is not None and el.text and el.text.strip() else None


def _campos_v1(p: ET.Element) -> dict:
    conta = p.find("contaDestino")
    barras = _texto(p.find("codigoBarras"))
    segunda_via = p.find("segundaVia")
    return {
        "protocolo": _texto(p.find("protocolo")),
        "data": _texto(p.find("dataPagamento")),
        "valor": _texto(p.find("valor")),
        "forma": _texto(p.find("tipo")),
        "favorecido": _texto(p.find("favorecido/nome")),
        "cnpj": _texto(p.find("favorecido/cnpj")),
        "centro_custo": _texto(p.find("centroCusto")),
        "conta_destino": _conta(conta.get("banco"), conta.get("agencia"), conta.get("conta"))
        if conta is not None else (f"BOL:{barras}" if barras else None),
        "via": "2" if segunda_via is not None else "1",
        "emitido_em": segunda_via.get("emitidoEm") if segunda_via is not None else None,
    }


def _campos_v2(r: ET.Element) -> dict:
    fav = r.find("Fav")
    conta = r.find("Conta")
    barras = _texto(r.find("CodBarras"))
    return {
        "protocolo": r.get("protocolo"),
        "data": r.get("data"),
        "valor": r.get("vlr"),
        "forma": r.get("forma"),
        "favorecido": _texto(fav),
        "cnpj": fav.get("cnpj") if fav is not None else None,
        "centro_custo": _texto(r.find("CC")),
        "conta_destino": _conta(conta.get("b"), conta.get("a"), conta.get("c"))
        if conta is not None else (f"BOL:{barras}" if barras else None),
        "via": r.get("via") or "1",
        "emitido_em": r.get("emitido"),
    }


def _conta(banco, agencia, numero) -> str:
    return f"{banco or ''}/{agencia or ''}/{numero or ''}"
