"""Leitor tolerante das planilhas de comprovantes.

- Lê todas as abas, menos 'aux' (mapa de forma de pagamento, sem pagamentos).
  Abas como 'Abr-26' e "Abr-26'" têm dados diferentes: todas são lidas.
- O cabeçalho pode estar em qualquer uma das primeiras linhas e com nomes diferentes;
  ele é achado pela primeira linha em que ao menos 7 dos 9 campos são reconhecidos.
- Linhas vazias são puladas; a linha TOTAL vira rodapé (só traz a soma).
"""

from pathlib import Path

import openpyxl

from ..normalizacao import chave_nome
from .comum import Leitura, novo_registro, novo_rodape

# Os 27 nomes de coluna vistos na base, agrupados por campo.
SINONIMOS = {
    "protocolo": ("ID", "Protocolo", "protocolo"),
    "data": ("Dt. Pagamento", "Data", "data_pgto"),
    "valor": ("Valor (R$)", "Valor", "vlr"),
    "favorecido": ("Fornecedor", "Favorecido", "razao_social"),
    "cnpj": ("CNPJ/CPF", "CNPJ", "cnpj"),
    "centro_custo": ("C. Custo", "Centro de Custo", "cc"),
    "forma": ("Meio de pagamento", "Forma", "tipo"),
    "conta_destino": ("Dados bancários", "Conta destino", "destino"),
    "via": ("Emissão", "Via", "via"),
}
_COLUNA_PARA_CAMPO = {chave_nome(nome): campo for campo, nomes in SINONIMOS.items()
                      for nome in nomes}
ABAS_IGNORADAS = {"AUX"}
LINHAS_PROCURA_CABECALHO = 10


def ler_excel(caminho: Path) -> Leitura:
    leitura = Leitura()
    livro = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
    try:
        for aba in livro.worksheets:
            if aba.title.strip().upper() in ABAS_IGNORADAS:
                leitura.ocorrencias["aba_aux_ignorada"] += 1
                continue
            _ler_aba(aba, caminho.name, leitura)
    finally:
        livro.close()
    return leitura


def mapear_cabecalho(linha: tuple) -> dict[int, str] | None:
    """Índice da coluna -> campo, se a linha parecer um cabeçalho (≥ 7 campos reconhecidos)."""
    mapa = {}
    for indice, celula in enumerate(linha):
        if isinstance(celula, str) and (campo := _COLUNA_PARA_CAMPO.get(chave_nome(celula))):
            mapa[indice] = campo
    return mapa if len(set(mapa.values())) >= 7 else None


def _ler_aba(aba, arquivo: str, leitura: Leitura) -> None:
    mapa = None
    for numero, linha in enumerate(aba.iter_rows(values_only=True), start=1):
        if mapa is None:
            if numero > LINHAS_PROCURA_CABECALHO:
                break
            if mapa := mapear_cabecalho(linha):
                leitura.ocorrencias[f"cabecalho_na_linha_{numero}"] += 1
            continue
        if all(c is None or (isinstance(c, str) and not c.strip()) for c in linha):
            leitura.ocorrencias["linha_vazia"] += 1
            continue
        if any(isinstance(c, str) and c.strip().upper() == "TOTAL" for c in linha):
            numeros = [c for c in linha if isinstance(c, int | float)]
            leitura.rodapes.append(
                novo_rodape(arquivo, numero, None, float(numeros[0]) if numeros else None,
                            aba=aba.title))
            continue
        brutos = {campo: linha[i] for i, campo in mapa.items() if i < len(linha)}
        brutos = {k: (v.strip() or None) if isinstance(v, str) else v for k, v in brutos.items()}
        leitura.registros.append(novo_registro(arquivo, "excel", numero, brutos, aba=aba.title))
    if mapa is None:
        leitura.ocorrencias["aba_sem_cabecalho"] += 1
    else:
        leitura.ocorrencias["abas_lidas"] += 1
