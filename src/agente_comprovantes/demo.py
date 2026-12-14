"""Base sintética de demonstração: pessoas, fornecedores e pagamentos inventados.

Serve para mostrar o Ledger sem nenhum dado de ninguém (capturas de tela, banca) e para testar o
chat de ponta a ponta sem a base do case. Os arquivos passam pelo mesmo caminho da base real:
um TXT no layout `;` com cabeçalho é lido por `atualizacao.atualizar`, que padroniza, confere os
invariantes e publica `pagamentos.parquet` + `versao.json`.

CNPJs na faixa 99.9xx (não existe na base do case); e-mails em @demo.example.
"""

from datetime import date
from pathlib import Path

import openpyxl

from .atualizacao import atualizar

CENTROS_DE_CUSTO = {
    "CC-MKT-01": "Marketing",
    "CC-TEC-01": "Tech",
    "CC-FIN-01": "Finanças",
    "CC-RH-02": "RH",
}

FORNECEDORES = {
    "99.901.001/0001-00": ("Brisa Gráfica Ltda", "CC-MKT-01"),
    "99.901.002/0001-00": ("Cume Software S.A.", "CC-TEC-01"),
    "99.901.003/0001-00": ("Delta Eventos ME", "CC-MKT-01"),
    "99.901.004/0001-00": ("Estrela Limpeza Ltda", "CC-FIN-01"),
}

SOLICITANTES = [
    ("Bia Teixeira", "bia.teixeira@demo.example", "Marketing", "UDEMO01"),
    ("Caio Nunes", "caio.nunes@demo.example", "Tech", "UDEMO02"),
    ("Duda Prado", "duda.prado@demo.example", "Finanças", "UDEMO03"),
]

# protocolo, data, valor, CNPJ, CC, forma, conta ou boleto
PAGAMENTOS = [
    (
        "PAG-2026-900001",
        date(2026, 11, 3),
        4380.00,
        "99.901.001/0001-00",
        "CC-MKT-01",
        "PIX",
        "341/1001/45678-9",
    ),
    (
        "PAG-2026-900002",
        date(2026, 11, 18),
        1215.40,
        "99.901.001/0001-00",
        "CC-MKT-01",
        "TED",
        "001/2002/11223-4",
    ),
    (
        "PAG-2026-900003",
        date(2026, 11, 10),
        12900.00,
        "99.901.002/0001-00",
        "CC-TEC-01",
        "Boleto",
        "BOL:23790123456789012345678901234567890123456789012",
    ),
    (
        "PAG-2026-900004",
        date(2026, 11, 25),
        7650.00,
        "99.901.003/0001-00",
        "CC-MKT-01",
        "PIX",
        "237/3003/99887-6",
    ),
    (
        "PAG-2026-900005",
        date(2026, 11, 28),
        2000.00,
        "99.901.004/0001-00",
        "CC-FIN-01",
        "TED",
        "104/4004/55443-2",
    ),
]

# Pedidos que mostram as três ações (com a Bia, de Marketing, logada)
PEDIDO_ENVIO = (
    "Preciso do comprovante do pagamento de 25/11/2026 da Delta Eventos ME, no valor de R$ 7.650,00."
)
PEDIDO_AMBIGUO = "Oi! Pode me mandar o comprovante da Brisa Gráfica Ltda de novembro?"
RESPOSTA_AMBIGUO = "Foi o de R$ 4.380,00."
PEDIDO_OUTRA_AREA = "Preciso do comprovante do boleto da Cume Software S.A. de 10/11/2026."

CABECALHO = "protocolo;data;valor;favorecido;cnpj;centro_custo;forma;conta_destino;via"
_MESES = "jan fev mar abr mai jun jul ago set out nov dez".split()


def valor_br(valor: float) -> str:
    return "R$ " + f"{valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def linha_txt(protocolo, data, valor, cnpj, cc, forma, conta) -> str:
    """Uma linha no layout `;` com cabeçalho, com data e valor como nos arquivos reais."""
    nome = FORNECEDORES[cnpj][0]
    data_txt = f"{data.day:02d}-{_MESES[data.month - 1]}-{data.year}"
    return ";".join([protocolo, data_txt, valor_br(valor), nome, cnpj, cc, forma, conta, "1"])


def gravar_txt(caminho: Path, linhas: list[str]) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text("\n".join([CABECALHO, *linhas]) + "\n", encoding="utf-8")


def gravar_cadastro(caminho: Path) -> None:
    livro = openpyxl.Workbook()
    abas = {
        "centros_de_custo": (["codigo", "area_dona"], list(CENTROS_DE_CUSTO.items())),
        "fornecedores": (
            ["cnpj", "razao_social", "centro_custo_padrao"],
            [(cnpj, nome, cc) for cnpj, (nome, cc) in FORNECEDORES.items()],
        ),
        "solicitantes": (["nome", "email", "area", "id_slack"], SOLICITANTES),
    }
    livro.remove(livro.active)
    for nome, (cabecalho, linhas) in abas.items():
        aba = livro.create_sheet(nome)
        aba.append(cabecalho)
        for linha in linhas:
            aba.append(list(linha))
    caminho.parent.mkdir(parents=True, exist_ok=True)
    livro.save(caminho)


def criar_base_demo(pasta: Path) -> dict:
    """Monta a base de demonstração em `pasta` e publica a primeira versão.

    pasta/entrada/        arquivos de pagamento (onde o demo_dado_novo.py põe os novos)
    pasta/cadastro.xlsx   cadastro fictício
    pasta/processado/     base publicada (pagamentos.parquet, versao.json...)
    pasta/saida/          rastros e fila do chat da demonstração
    """
    pasta = Path(pasta)
    caminhos = caminhos_demo(pasta)
    gravar_cadastro(caminhos["cadastro"])
    gravar_txt(caminhos["entrada"] / "pagamentos_nov.txt", [linha_txt(*p) for p in PAGAMENTOS])
    caminhos["saida"].mkdir(parents=True, exist_ok=True)
    r = atualizar(caminhos["entrada"], caminhos["cadastro"], caminhos["processado"])
    if r.codigo != 0:
        raise RuntimeError(f"base de demonstração não publicada: {r.situacao} {r.falhas}")
    return caminhos


def caminhos_demo(pasta: Path) -> dict:
    pasta = Path(pasta)
    return {
        "pasta": pasta,
        "entrada": pasta / "entrada",
        "cadastro": pasta / "cadastro.xlsx",
        "processado": pasta / "processado",
        "saida": pasta / "saida",
    }
