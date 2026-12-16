"""Avalia um decisor nos pedidos com gabarito.

Uso:
    python scripts/avaliar.py                      # regras, treino original (200 pedidos)
    python scripts/avaliar.py --reescritos         # regras, tests/dados/pedidos_reescritos.csv (60)
    python scripts/avaliar.py --agente claude-haiku-5-5            # IA x regras nos 200 + 60
    python scripts/avaliar.py --agente claude-haiku-5-5 --limite 5 # ensaio barato, 5 de cada

Mostra: acerto por ação, matriz de confusão, envios indevidos (meta: zero), se protocolo e
arquivo batem nos `enviar`, travas, e cada erro com texto, decisão, gabarito e motivo.
Com --agente: também tokens, custo, economia do cache e tempo por pedido, e grava os rastros
em saida/avaliacao/.
"""

import argparse
import csv
import json
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from agente_comprovantes.agente.ferramentas import Ferramentas  # noqa: E402
from agente_comprovantes.agente.pedidos import extrair, ler_pedidos  # noqa: E402
from agente_comprovantes.agente.politica import decidir_por_regras  # noqa: E402
from agente_comprovantes.tratamento.cadastro import carregar_cadastro  # noqa: E402

PASTA_BASE = RAIZ / "data" / "base_candidato"
PAGAMENTOS = RAIZ / "data" / "processado" / "pagamentos.parquet"
GABARITO = PASTA_BASE / "treino" / "respostas_treino.csv"
REESCRITOS = RAIZ / "tests" / "dados" / "pedidos_reescritos.csv"
SAIDA_AVALIACAO = RAIZ / "saida" / "avaliacao"
ACOES = ("enviar", "pedir_informacao", "escalar")


def carregar(reescritos: bool):
    cad = carregar_cadastro(PASTA_BASE / "centros_de_custo.xlsx")
    pedidos = {p["id_pedido"]: p for p in ler_pedidos(PASTA_BASE / "pedidos", cad)}
    ferr = Ferramentas(cad, PAGAMENTOS, list(pedidos.values()))
    return ferr, casos_de(pedidos, reescritos)


def casos_de(pedidos: dict, reescritos: bool) -> list:
    gabarito = {g["id_pedido"]: g for g in csv.DictReader(open(GABARITO, encoding="utf-8"))}
    if not reescritos:
        return [(pedidos[i], g) for i, g in gabarito.items()]
    casos = []
    for linha in csv.DictReader(open(REESCRITOS, encoding="utf-8")):
        original = pedidos[linha["id_pedido"]]
        casos.append(({**original, "texto": linha["texto_reescrito"]}, gabarito[linha["id_pedido"]]))
    return casos


def avaliar(ferr, casos, decidir=decidir_por_regras, paralelo: int = 1) -> dict:
    def um(caso):
        pedido, gab = caso
        pedido = {**pedido, **extrair(pedido["texto"])}
        inicio = time.perf_counter()
        d = decidir(pedido, ferr)
        segundos = d["rastro"]["segundos"] if "rastro" in d else time.perf_counter() - inicio
        return pedido, d, gab, segundos

    inicio = time.perf_counter()
    if paralelo > 1:
        with ThreadPoolExecutor(paralelo) as pool:
            brutos = list(pool.map(um, casos))
    else:
        brutos = [um(c) for c in casos]
    parede = time.perf_counter() - inicio
    resultados = [(p, d, g) for p, d, g, _ in brutos]

    confusao = Counter((g["acao"], d["acao"]) for _, d, g in resultados)
    acertos = sum(d["acao"] == g["acao"] for _, d, g in resultados)
    indevidos = [
        (p, d, g)
        for p, d, g in resultados
        if d["acao"] == "enviar" and (g["acao"] != "enviar" or d["protocolo"] != g["protocolo"])
    ]
    enviar_ok = [(d, g) for _, d, g in resultados if d["acao"] == g["acao"] == "enviar"]
    rastros = [d["rastro"] for _, d, _ in resultados if "rastro" in d]
    return {
        "total": len(resultados),
        "acertos": acertos,
        "confusao": confusao,
        "por_acao": {
            a: (confusao[(a, a)], sum(v for (g, _), v in confusao.items() if g == a)) for a in ACOES
        },
        "envios_indevidos": indevidos,
        "protocolo_ok": sum(d["protocolo"] == g["protocolo"] for d, g in enviar_ok),
        "arquivo_ok": sum(d["arquivo"] == g["arquivo"] for d, g in enviar_ok),
        "enviar_ok": len(enviar_ok),
        "travas": sum(d["trava_acionada"] for _, d, _ in resultados),
        "falhas": sum(bool(r["falha"]) for r in rastros),
        "erros": [
            (p, d, g)
            for p, d, g in resultados
            if d["acao"] != g["acao"]
            or (d["acao"] == "enviar" and (d["protocolo"], d["arquivo"]) != (g["protocolo"], g["arquivo"]))
        ],
        "segundos_por_pedido": sum(s for *_, s in brutos) / len(brutos),
        "segundos_parede": parede,
        "rastros": rastros,
        **_somar_uso(rastros),
    }


def _somar_uso(rastros: list[dict]) -> dict:
    tokens = Counter()
    for r in rastros:
        tokens.update(r["tokens"])
    return {
        "tokens": dict(tokens),
        "custo_usd": sum(r["custo_usd"] for r in rastros),
        "custo_sem_cache_usd": sum(r["custo_sem_cache_usd"] for r in rastros),
        "turnos_medio": sum(r["turnos"] for r in rastros) / len(rastros) if rastros else 0,
    }


def imprimir(r: dict, titulo: str, mostrar_erros: bool = True) -> None:
    print(f"\n=== {titulo} ===")
    print(f"Acerto da ação: {r['acertos']}/{r['total']} ({100 * r['acertos'] / r['total']:.1f}%)")
    for a, (ok, tot) in r["por_acao"].items():
        print(f"  {a:17} {ok:3}/{tot:<3} ({100 * ok / tot if tot else 0:.0f}%)")
    print("\nMatriz de confusão (linhas = gabarito, colunas = decisão):")
    print(f"  {'':17}" + "".join(f"{a:>18}" for a in ACOES))
    for g in ACOES:
        print(f"  {g:17}" + "".join(f"{r['confusao'][(g, d)]:>18}" for d in ACOES))
    print(f"\nEnvios indevidos (meta 0): {len(r['envios_indevidos'])}")
    print(
        f"Nos 'enviar' certos: protocolo bate {r['protocolo_ok']}/{r['enviar_ok']}, "
        f"arquivo bate {r['arquivo_ok']}/{r['enviar_ok']}"
    )
    print(f"Trava final acionada: {r['travas']}")
    if r["rastros"]:
        sem_cache = r["custo_sem_cache_usd"]
        economia = 100 * (sem_cache - r["custo_usd"]) / sem_cache if sem_cache else 0
        print(f"Falhas do agente (viraram escalar): {r['falhas']}")
        print(
            f"Custo: US$ {r['custo_usd']:.4f} · sem cache seria US$ {sem_cache:.4f} "
            f"(economia de {economia:.0f}%)"
        )
        print(f"Tokens: {r['tokens']} · turnos por pedido: {r['turnos_medio']:.1f}")
    print(f"Tempo por pedido: {r['segundos_por_pedido']:.3f} s (parede: {r['segundos_parede']:.1f} s)")
    if not mostrar_erros:
        return
    print(f"\nErros ({len(r['erros'])}):")
    for p, d, g in r["erros"]:
        print(f"- {p['id_pedido']} [{p['area']}] {p['texto']}")
        print(f"    decisão:  {d['acao']} {d['protocolo']} {d['arquivo']} — {d['justificativa']}")
        print(f"    gabarito: {g['acao']} {g['protocolo']} {g['arquivo']} — {g['motivo']}")


def comparar(linhas: list[tuple[str, str, dict]]) -> None:
    """Tabela lado a lado: (conjunto, decisor, resultado)."""
    print("\n=== Comparação ===")
    print(
        f"{'conjunto':11}{'decisor':20}{'acerto':>16}{'env.indevidos':>15}{'travas':>8}{'falhas':>8}"
        f"{'US$/pedido':>12}{'s/pedido':>10}"
    )
    for conjunto, decisor, r in linhas:
        custo = r["custo_usd"] / r["total"] if r["rastros"] else 0.0
        acerto = f"{r['acertos']}/{r['total']} ({100 * r['acertos'] / r['total']:.0f}%)"
        print(
            f"{conjunto:11}{decisor:20}{acerto:>16}{len(r['envios_indevidos']):>15}{r['travas']:>8}"
            f"{r['falhas']:>8}{custo:>12.5f}{r['segundos_por_pedido']:>10.2f}"
        )


def gravar_rastros(r: dict, modelo: str, conjunto: str) -> Path:
    SAIDA_AVALIACAO.mkdir(parents=True, exist_ok=True)
    caminho = SAIDA_AVALIACAO / f"rastros_{modelo}_{conjunto}.jsonl"
    with open(caminho, "w", encoding="utf-8") as f:
        for rastro in r["rastros"]:
            f.write(json.dumps(rastro, ensure_ascii=False, default=str) + "\n")
    return caminho


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("--reescritos", action="store_true", help="só regras: usar os 60 reescritos")
    args.add_argument("--agente", help="modelo do agente, ex.: claude-haiku-5-5")
    args.add_argument("--esforco", default="medium", help="effort do Claude (low/medium/high)")
    args.add_argument("--paralelo", type=int, default=5)
    args.add_argument("--limite", type=int, help="usar só os N primeiros pedidos de cada conjunto")
    a = args.parse_args()

    if not a.agente:
        ferr, casos = carregar(a.reescritos)
        imprimir(avaliar(ferr, casos), "pedidos reescritos (60)" if a.reescritos else "treino original (200)")
        return

    from agente_comprovantes.agente.agente import decidir_com_agente
    from agente_comprovantes.agente.llm import criar_cliente

    load_dotenv(RAIZ / ".env")
    cliente = criar_cliente(a.agente, esforco=a.esforco)
    ferr, _ = carregar(False)

    def agente(pedido, ferr):
        return decidir_com_agente(pedido, ferr, cliente)

    tabela = []
    for conjunto, reescritos in (("treino", False), ("reescritos", True)):
        casos = casos_de(ferr.pedidos, reescritos)[: a.limite]
        regras = avaliar(ferr, casos)
        ia = avaliar(ferr, casos, agente, paralelo=a.paralelo)
        imprimir(ia, f"{conjunto} ({len(casos)}) — agente {a.agente}")
        print(f"Rastros: {gravar_rastros(ia, a.agente.replace(':', '_'), conjunto)}")
        tabela += [(conjunto, "regras", regras), (conjunto, a.agente, ia)]
    comparar(tabela)


if __name__ == "__main__":
    main()
