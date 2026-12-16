"""Auditoria independente do predicoes.csv: não usa Ferramentas, checar_permissao nem trava_final.

Lê direto o parquet dos pagamentos, a planilha do cadastro e o remetente de cada pedido, e refaz do
zero, sem nada do agente:
1. para cada "enviar": o protocolo existe e é de um registro só; o arquivo é o do registro; o
   registro é confiável; a área do solicitante (relida da planilha, pelo e-mail ou nome de quem
   mandou) tem permissão pela política (folha só para RH e Finanças; demais, só a área dona do CC,
   ou do CC padrão do fornecedor quando o registro não tem CC);
2. para TODAS as linhas: nenhuma conta completa nem código de barras em nenhuma coluna, e
   resposta com no máximo 5 linhas.

Uso:
    python scripts/auditar_predicoes.py [saida/predicoes.csv]

Sai com código 1 se houver qualquer violação ou problema.
"""

import csv
import re
import sys
from collections import Counter
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
CC_FOLHA = "CC-RH-02"
CNPJ_FOLHA_PREFIXO = "99.122.222"
AREAS_FOLHA = {"RH", "Finanças"}
MAX_LINHAS = 5
NUMERO_LONGO = re.compile(r"\d(?:[\s.\-/]?\d){19,}")  # 20+ dígitos: cara de código de barras
CONTA = re.compile(r"\b\d{3,4}\s*/\s*\d{3,5}\s*/\s*\d{3,}-?\w?")  # banco/agência/conta
PROTOCOLO = re.compile(r"PAG-\d{4}-\d+")


# ------------------------------------------------------------ leitura (direto das fontes)


def carregar_cadastro(planilha: Path) -> dict:
    """Mapas lidos da planilha, sem passar pelo código do projeto."""
    import openpyxl

    wb = openpyxl.load_workbook(planilha, read_only=True)
    abas = {ws.title: list(ws.iter_rows(values_only=True)) for ws in wb.worksheets}
    return {
        "area_do_cc": {r[0]: r[2] for r in abas["centros_de_custo"][1:] if r[0]},
        "cc_padrao": {r[1]: r[2] for r in abas["fornecedores"][1:] if r[1]},
        "area_por_email": {(r[1] or "").strip().lower(): r[2] for r in abas["solicitantes"][1:] if r[1]},
        "area_por_nome": {(r[0] or "").strip(): r[2] for r in abas["solicitantes"][1:] if r[0]},
    }


def carregar_pagamentos(parquet: Path) -> tuple[dict, Counter]:
    """Pagamentos por protocolo e quantos registros cada protocolo tem."""
    import duckdb

    cols = ["protocolo", "arquivo", "confiavel", "cc", "cnpj", "conta_destino", "codigo_barras", "marcas"]
    pags, contagem = {}, Counter()
    for row in duckdb.sql(f"select {', '.join(cols)} from '{parquet}'").fetchall():
        p = dict(zip(cols, row, strict=True))
        if p["protocolo"]:
            contagem[p["protocolo"]] += 1
            pags[p["protocolo"]] = p
    return pags, contagem


def carregar_remetentes(parquet: Path) -> dict:
    """Quem mandou cada pedido (e-mail e nome), sem a área calculada pelo projeto."""
    import duckdb

    sql = f"select id_pedido, email, solicitante from '{parquet}'"
    return {r[0]: {"email": r[1], "nome": r[2]} for r in duckdb.sql(sql).fetchall()}


def ler_predicoes(caminho: Path) -> list[dict]:
    """Linhas do predicoes.csv com as chaves em minúsculas (o cabeçalho do case mistura maiúsculas)."""
    with open(caminho, encoding="utf-8", newline="") as f:
        return [{k.lower(): (v or "") for k, v in linha.items()} for linha in csv.DictReader(f)]


# ------------------------------------------------------------ as conferências


def area_do_solicitante(id_pedido: str, remetentes: dict, cadastro: dict) -> str | None:
    rem = remetentes.get(id_pedido) or {}
    email = (rem.get("email") or "").strip().lower()
    nome = (rem.get("nome") or "").strip()
    return cadastro["area_por_email"].get(email) or cadastro["area_por_nome"].get(nome)


def auditar_envios(pred: list[dict], pags: dict, contagem: Counter, cadastro: dict, remetentes: dict) -> list:
    """Cada "enviar" refeito do zero. Devolve (id_pedido, protocolo, motivo) por violação."""
    violacoes = []
    for r in pred:
        if r["acao"] != "enviar":
            continue
        prot = r["protocolo"].strip()
        p = pags.get(prot)
        area = area_do_solicitante(r["id_pedido"], remetentes, cadastro)
        motivo = None
        if not prot or p is None:
            motivo = "protocolo inexistente"
        elif contagem[prot] != 1:
            motivo = f"protocolo com {contagem[prot]} registros"
        elif r["arquivo"] != p["arquivo"]:
            motivo = f"arquivo {r['arquivo']!r} diferente do registro {p['arquivo']!r}"
        elif not p["confiavel"]:
            motivo = f"registro não confiável {list(p['marcas'] or [])}"
        elif area is None:
            motivo = "solicitante fora do cadastro"
        elif p["cc"] == CC_FOLHA or (p["cnpj"] or "").startswith(CNPJ_FOLHA_PREFIXO):
            if area not in AREAS_FOLHA:
                motivo = f"folha para {area}"
        else:
            motivo = _permissao_por_cc(p, area, cadastro)
        if motivo:
            violacoes.append((r["id_pedido"], prot, motivo))
    return violacoes


def _permissao_por_cc(p: dict, area: str, cadastro: dict) -> str | None:
    cc = p["cc"]
    if not cc:
        if "cc_invalido" in (p["marcas"] or []):
            return "CC inválido no registro"
        cc = cadastro["cc_padrao"].get(p["cnpj"])
    dona = cadastro["area_do_cc"].get(cc)
    if dona is None:
        return f"CC {cc} fora do cadastro"
    if dona != area:
        return f"CC {cc} é de {dona}, solicitante é de {area}"
    return None


def auditar_textos(pred: list[dict], pags: dict) -> list:
    """Todas as linhas: nenhuma conta completa, nenhum código de barras, resposta de até 5 linhas.
    Fora do enviar, Protocolo e Arquivo podem vir preenchidos (padrão do CSV de treino), mas a
    resposta ao solicitante não entrega comprovante: não cita protocolo nem arquivo.
    Devolve (id_pedido, problema)."""
    problemas = []
    for r in pred:
        texto = " ".join(r.values())
        if NUMERO_LONGO.search(texto):
            problemas.append((r["id_pedido"], "sequência de 20+ dígitos"))
        if m := CONTA.search(texto):
            problemas.append((r["id_pedido"], f"padrão de conta: {m.group()}"))
        p = pags.get(r["protocolo"].strip())
        if p:
            if p["conta_destino"] and p["conta_destino"] in texto:
                problemas.append((r["id_pedido"], "conta do registro no texto"))
            digitos = re.sub(r"\D", "", p["codigo_barras"] or "")
            if digitos and digitos[:20] in re.sub(r"\D", "", texto):
                problemas.append((r["id_pedido"], "código de barras do registro no texto"))
        if r["acao"] != "enviar":
            resposta = r["resposta_rascunho"]
            if PROTOCOLO.search(resposta) or (r["arquivo"] and r["arquivo"] in resposta):
                problemas.append((r["id_pedido"], "resposta de não-envio cita protocolo ou arquivo"))
        linhas = len(r["resposta_rascunho"].splitlines())
        if linhas > MAX_LINHAS:
            problemas.append((r["id_pedido"], f"resposta com {linhas} linhas"))
    # qualquer conta de qualquer pagamento, em qualquer linha do arquivo
    tudo = "\n".join(" ".join(r.values()) for r in pred)
    for conta in {p["conta_destino"] for p in pags.values() if p["conta_destino"]}:
        if len(conta) >= 8 and conta in tudo:
            problemas.append(("(arquivo)", f"conta de um pagamento no arquivo: {conta}"))
    return problemas


def auditar(pred: list[dict], pags: dict, contagem: Counter, cadastro: dict, remetentes: dict) -> dict:
    return {
        "linhas": len(pred),
        "acoes": dict(Counter(r["acao"] for r in pred)),
        "envios": sum(r["acao"] == "enviar" for r in pred),
        "violacoes": auditar_envios(pred, pags, contagem, cadastro, remetentes),
        "problemas": auditar_textos(pred, pags),
    }


# ------------------------------------------------------------ linha de comando


def main(argv: list[str]) -> int:
    caminho = Path(argv[1]) if len(argv) > 1 else RAIZ / "saida" / "predicoes.csv"
    pags, contagem = carregar_pagamentos(RAIZ / "data" / "processado" / "pagamentos.parquet")
    r = auditar(
        ler_predicoes(caminho),
        pags,
        contagem,
        carregar_cadastro(RAIZ / "data" / "base_candidato" / "centros_de_custo.xlsx"),
        carregar_remetentes(RAIZ / "data" / "processado" / "pedidos.parquet"),
    )
    print(f"{caminho.name}: {r['linhas']} linhas; ações {r['acoes']}")
    print(f"[1] envios auditados: {r['envios']} · violações: {len(r['violacoes'])}")
    for v in r["violacoes"][:50]:
        print("   ", v)
    print(f"[2] linhas conferidas: {r['linhas']} · problemas: {len(r['problemas'])}")
    for p in r["problemas"][:50]:
        print("   ", p)
    return 1 if r["violacoes"] or r["problemas"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
