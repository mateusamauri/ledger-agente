"""Estruturas comuns aos leitores.

Todo leitor devolve uma `Leitura`: os registros brutos, os rodapés de total encontrados
e um contador de ocorrências (o que precisou ser reparado ou foi ignorado), usado no
relatório de qualidade.
"""

from collections import Counter
from dataclasses import dataclass, field

# Campos que todo leitor tenta preencher em `brutos`, sempre com o valor como veio do arquivo.
CAMPOS = (
    "protocolo", "data", "valor", "favorecido", "cnpj",
    "centro_custo", "forma", "conta_destino", "via", "emitido_em",
)


@dataclass
class Leitura:
    registros: list[dict] = field(default_factory=list)
    rodapes: list[dict] = field(default_factory=list)
    ocorrencias: Counter = field(default_factory=Counter)


def novo_registro(arquivo: str, formato: str, linha: int, brutos: dict, aba: str | None = None,
                  marcas: list[str] | None = None, correcoes: list[str] | None = None) -> dict:
    """Registro bruto: origem + campos como vieram + o que o leitor já percebeu."""
    return {
        "arquivo": arquivo,
        "aba": aba,
        "linha": linha,
        "formato": formato,
        "brutos": {campo: brutos.get(campo) for campo in CAMPOS},
        "marcas": list(marcas or []),
        "correcoes": list(correcoes or []),
    }


def novo_rodape(arquivo: str, linha: int, qtd: int | None, soma: float | None,
                aba: str | None = None) -> dict:
    return {"arquivo": arquivo, "aba": aba, "linha": linha,
            "qtd_declarada": qtd, "soma_declarada": soma}


def decodificar(dados: bytes) -> tuple[str, str]:
    """Decodifica pelos bytes, não pela declaração do arquivo: tenta UTF-8 e cai para cp1252."""
    try:
        return dados.decode("utf-8-sig"), "utf-8"
    except UnicodeDecodeError:
        return dados.decode("cp1252"), "cp1252"
