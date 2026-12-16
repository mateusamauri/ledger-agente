"""Cadastro: centros de custo, fornecedores e solicitantes (centros_de_custo.xlsx)."""

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import openpyxl

from .normalizacao import chave_nome, limpar_texto, normalizar_cnpj


@dataclass
class Cadastro:
    area_do_cc: dict[str, str] = field(default_factory=dict)        # 'CC-MKT-01' -> 'Marketing'
    fornecedores: dict[str, dict] = field(default_factory=dict)     # cnpj -> {nome, cc_padrao}
    cnpjs_por_nome: dict[str, set] = field(default_factory=lambda: defaultdict(set))
    solicitantes: list[dict] = field(default_factory=list)

    @property
    def ccs_validos(self) -> set[str]:
        return set(self.area_do_cc)

    def cnpj_pelo_nome(self, nome: str | None) -> str | None:
        """CNPJ do fornecedor cujo nome bate exatamente (sem acento/caixa) e é único."""
        cnpjs = self.cnpjs_por_nome.get(chave_nome(nome), set())
        return next(iter(cnpjs)) if len(cnpjs) == 1 else None


def carregar_cadastro(caminho: Path) -> Cadastro:
    livro = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
    cad = Cadastro()
    try:
        for linha in _linhas(livro["centros_de_custo"]):
            cad.area_do_cc[linha["codigo"]] = linha["area_dona"]
        for linha in _linhas(livro["fornecedores"]):
            cnpj, _ = normalizar_cnpj(linha["cnpj"])
            nome = limpar_texto(linha["razao_social"])
            cad.fornecedores[cnpj] = {"nome": nome, "cc_padrao": linha["centro_custo_padrao"]}
            cad.cnpjs_por_nome[chave_nome(nome)].add(cnpj)
        cad.solicitantes = list(_linhas(livro["solicitantes"]))
    finally:
        livro.close()
    return cad


def _linhas(aba):
    linhas = aba.iter_rows(values_only=True)
    cabecalho = next(linhas)
    for valores in linhas:
        if any(v is not None for v in valores):
            yield {c: (v.strip() if isinstance(v, str) else v)
                   for c, v in zip(cabecalho, valores, strict=False)}
