"""Leitor tolerante dos TXT de comprovantes.

Três layouts (detectados pela primeira linha não vazia):
- 'pv':    delimitado por ';' com cabeçalho (o cabeçalho pode se repetir no meio);
- 'pipe':  delimitado por '|' sem cabeçalho;
- 'fixo':  largura fixa de 103 caracteres.

Reparos (sempre registrados no próprio registro):
- linha com um separador a menos (dois campos grudados): procura o único ponto de corte
  que deixa todos os campos com formato válido;
- linha com '||' duplicado (um campo vazio a mais): remove o campo vazio que deixa
  todos os campos com formato válido;
- linha de largura fixa truncada: mantém os campos completos, o nome parcial, e marca.
"""

import re
from pathlib import Path

from ..normalizacao import normalizar_data
from .comum import Leitura, decodificar, novo_registro, novo_rodape

ORDEM_PV = ("protocolo", "data", "valor", "favorecido", "cnpj",
            "centro_custo", "forma", "conta_destino", "via")
ORDEM_PIPE = ("data", "favorecido", "cnpj", "valor", "forma",
              "centro_custo", "protocolo", "via", "conta_destino")
# (campo, início, fim) do layout de largura fixa
LAYOUT_FIXO = (("data", 0, 8), ("valor", 8, 21), ("cnpj", 21, 35), ("favorecido", 35, 75),
               ("centro_custo", 75, 85), ("protocolo", 85, 99), ("forma", 99, 102),
               ("via", 102, 103))
LARGURA_FIXA = 103

# Formato aceitável de cada campo, usado só para decidir onde cortar/remover nos reparos.
# Todos aceitam vazio, porque campos vazios existem de verdade na base.
_FORMATO = {
    "protocolo": r"(PAG-?\d{4}-?\d{6})?",
    "data": r"(\d{2}/\d{2}/(\d{2}|\d{4})|\d{4}-\d{2}-\d{2}|\d{2}-[a-zç]{3}-\d{4})?",
    "valor": r"((R\$ ?)?-?\d([\d.,]*\d)?)?",
    # nenhum nome do cadastro tem dígito, e todos começam com letra
    "favorecido": r"([^\W\d_][^\d;|]*)?",
    # formatado (aceitando um dígito a menos em cada grupo e espaço após separador) ou só
    # dígitos; O pode estar no lugar de 0
    "cnpj": r"([\dOo]{1,2}\.\s?[\dOo]{2,3}\.\s?[\dOo]{2,3}/\s?[\dOo]{3,4}-\s?[\dOo]{1,2}"
            r"|[\dOo]{13,14})?",
    "centro_custo": r"[A-Za-z0-9-]*",
    "forma": r"[^\d;|]*",
    "conta_destino": r"[^;|]*",
    "via": r"[12]?",
}


def ler_txt(caminho: Path) -> Leitura:
    leitura = Leitura()
    texto, encoding = decodificar(caminho.read_bytes())
    leitura.ocorrencias[f"encoding_{encoding}"] += 1
    linhas = [linha.rstrip("\r") for linha in texto.split("\n")]

    primeira = next((linha for linha in linhas if linha.strip()), "")
    if primeira.startswith("protocolo;"):
        layout = "pv"
    elif "|" in primeira:
        layout = "pipe"
    else:
        layout = "fixo"
    leitura.ocorrencias[f"layout_{layout}"] += 1

    viu_cabecalho = False
    for numero, linha in enumerate(linhas, start=1):
        if not linha.strip():
            if numero < len(linhas):  # a quebra final do arquivo não conta como linha vazia
                leitura.ocorrencias["linha_vazia"] += 1
            continue
        if layout == "pv" and linha.startswith("protocolo;"):
            if viu_cabecalho:
                leitura.ocorrencias["cabecalho_repetido"] += 1
            viu_cabecalho = True
            continue
        if rodape := _ler_rodape(linha, caminho.name, numero):
            leitura.rodapes.append(rodape)
            continue
        if layout == "fixo":
            registro = _ler_fixo(linha, caminho.name, numero, leitura)
        else:
            sep, ordem = (";", ORDEM_PV) if layout == "pv" else ("|", ORDEM_PIPE)
            registro = _ler_delimitado(linha, sep, ordem, f"txt_{layout}", caminho.name,
                                       numero, leitura)
        leitura.registros.append(registro)
    return leitura


def _ler_rodape(linha: str, arquivo: str, numero: int) -> dict | None:
    if m := re.fullmatch(r"TOTAL[;|](\d+)[;|](-?[\d.]+)", linha.strip()):
        return novo_rodape(arquivo, numero, int(m[1]), float(m[2]))
    if m := re.fullmatch(r"9{8}TOTAL\s*(\d+)", linha.strip()):
        return novo_rodape(arquivo, numero, int(m[1]), None)
    return None


# ---------------------------------------------------------------- delimitados

def _ler_delimitado(linha, sep, ordem, formato, arquivo, numero, leitura) -> dict:
    partes = linha.split(sep)
    marcas, correcoes = [], []
    if len(partes) == len(ordem) - 1:
        partes, explicacao = _separar_grudados(partes, ordem)
        leitura.ocorrencias["reparo_separador_faltando" if partes else "linha_irrecuperavel"] += 1
        if partes:
            marcas.append("linha_reparada")
            correcoes.append(f"TXT: separador faltando entre {explicacao}")
    elif len(partes) == len(ordem) + 1:
        partes, explicacao = _remover_vazio_extra(partes, ordem)
        leitura.ocorrencias["reparo_separador_duplicado" if partes else "linha_irrecuperavel"] += 1
        if partes:
            marcas.append("linha_reparada")
            correcoes.append(f"TXT: separador '{sep}' duplicado antes de {explicacao}")
    elif len(partes) != len(ordem):
        partes = None
        leitura.ocorrencias["linha_irrecuperavel"] += 1

    if partes is None:
        return novo_registro(arquivo, formato, numero, {}, marcas=["linha_malformada"])
    brutos = {campo: (valor.strip() or None) for campo, valor in zip(ordem, partes, strict=True)}
    return novo_registro(arquivo, formato, numero, brutos, marcas=marcas, correcoes=correcoes)


def _valida(partes: list[str], ordem) -> bool:
    return all(re.fullmatch(_FORMATO[c], v.strip(), re.IGNORECASE)
               for c, v in zip(ordem, partes, strict=True))


def _separar_grudados(partes: list[str], ordem) -> tuple[list[str] | None, str]:
    """Testa cada ponto de corte de cada campo; fica com o único que deixa tudo válido.

    Se sobrar mais de um, prefere o que produz uma data válida de 2026
    (ex.: '10/06/20263983,05' -> '10/06/2026' + '3983,05', não '10/06/20' + '263983,05').
    """
    candidatos = []
    for i, campo in enumerate(partes):
        for k in range(1, len(campo)):
            novo = partes[:i] + [campo[:k], campo[k:]] + partes[i + 1:]
            if _valida(novo, ordem):
                candidatos.append((novo, f"{ordem[i]} e {ordem[i + 1]}"))
    if len(candidatos) > 1:
        idx = ordem.index("data")
        candidatos = [c for c in candidatos if normalizar_data(c[0][idx].strip())[1] is None]
    if len(candidatos) != 1:
        return None, ""
    return candidatos[0]


def _remover_vazio_extra(partes: list[str], ordem) -> tuple[list[str] | None, str]:
    candidatos = []
    for i, campo in enumerate(partes):
        if campo.strip():
            continue
        novo = partes[:i] + partes[i + 1:]
        if _valida(novo, ordem):
            candidatos.append((novo, ordem[min(i, len(ordem) - 1)]))
    # Remover o 1º ou o 2º de dois vazios seguidos dá o mesmo resultado.
    unicos = {tuple(c[0]): c for c in candidatos}
    if len(unicos) != 1:
        return None, ""
    return next(iter(unicos.values()))


# ---------------------------------------------------------------- largura fixa

def _ler_fixo(linha, arquivo, numero, leitura) -> dict:
    brutos, marcas, correcoes = {}, [], []
    truncada = len(linha) < LARGURA_FIXA
    for campo, inicio, fim in LAYOUT_FIXO:
        if len(linha) >= fim:
            brutos[campo] = linha[inicio:fim].strip() or None
        elif campo == "favorecido" and len(linha) > inicio:
            brutos[campo] = linha[inicio:].strip() or None  # nome parcial ainda ajuda na busca
        elif campo == "centro_custo" and re.fullmatch(r"CC-[A-Z]{2,3}-\d{2}", linha[inicio:].strip()):
            brutos[campo] = linha[inicio:].strip()  # só o preenchimento foi cortado; o código está inteiro
        else:
            brutos[campo] = None  # campo cortado: não usar pedaço
    if truncada:
        leitura.ocorrencias["linha_fixa_truncada"] += 1
        marcas.append("linha_truncada")
        correcoes.append(f"TXT fixo: linha com {len(linha)} de {LARGURA_FIXA} caracteres; "
                         "campos incompletos descartados")
    return novo_registro(arquivo, "txt_fixo", numero, brutos, marcas=marcas, correcoes=correcoes)
