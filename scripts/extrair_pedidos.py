"""Lê os 8.000 pedidos, extrai os campos por regras e mede a cobertura.

Uso:
    python scripts/extrair_pedidos.py [pasta_da_base]

Gera:
    data/processado/pedidos.parquet     pedidos no formato único + campos extraídos
    data/processado/extracao_pedidos.md cobertura da extração (só contagens)
E imprime os pedidos que as regras não conseguiram ler (vão para o modelo de linguagem).
"""

import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from agente_comprovantes.agente.pedidos import ler_e_extrair  # noqa: E402
from agente_comprovantes.tratamento.cadastro import carregar_cadastro  # noqa: E402

PASTA_BASE = RAIZ / "data" / "base_candidato"
SAIDA = RAIZ / "data" / "processado" / "pedidos.parquet"
RELATORIO = SAIDA.parent / "extracao_pedidos.md"

CAMPOS = ("fornecedor_citado", "data", "mes", "valor_exato", "valor_aproximado", "forma",
          "referencia_relativa")
# Da análise anterior (prompt da fase 3), para conferência.
ESPERADO = {"pedidos": 8000, "folha": 500, "data_iso": 551, "valor_aproximado": 500,
            "referencia_relativa": 100}


def apurar(pedidos: list[dict]) -> dict:
    n = {campo: sum(p[campo] is not None for p in pedidos) for campo in CAMPOS}
    n["pedidos"] = len(pedidos)
    n["folha"] = sum(p["folha"] for p in pedidos)
    n["data_iso"] = sum(1 for p in pedidos if p["data_texto"] and "-" in p["data_texto"])
    n["lido_por_regras"] = sum(p["lido_por_regras"] for p in pedidos)
    n["solicitante_no_cadastro"] = sum(p["solicitante_no_cadastro"] for p in pedidos)
    n["area_confere"] = sum(1 for p in pedidos if p.get("area_informada") in (None, p["area"]))
    n["sem_fornecedor_nem_folha"] = sum(1 for p in pedidos if not p["folha"] and not p["fornecedor_citado"])
    return n


def gerar_relatorio(pedidos: list[dict]) -> str:
    n = apurar(pedidos)
    total = n["pedidos"]
    canais = Counter(p["canal"] for p in pedidos)
    motivos = Counter(m for p in pedidos for m in p["motivos_nao_lido"])
    pct = lambda x: f"{100 * x / total:.1f}%"  # noqa: E731
    s = ["# Extração dos pedidos por regras\n",
         f"> Gerado por `scripts/extrair_pedidos.py` em {datetime.now():%d/%m/%Y %H:%M}.\n",
         "## Leitura\n",
         f"- {total} pedidos: " + ", ".join(f"{c} {q}" for c, q in sorted(canais.items())) + ".",
         f"- Solicitante encontrado no cadastro: {n['solicitante_no_cadastro']} "
         f"({pct(n['solicitante_no_cadastro'])}).",
         f"- Área informada (coluna do CSV ou assinatura do e-mail) igual à do cadastro: "
         f"{n['area_confere']} ({pct(n['area_confere'])}). A área usada é sempre a do cadastro.\n",
         "## Cobertura\n",
         f"**Lidos por regras, sem sobra:** {n['lido_por_regras']} de {total} ({pct(n['lido_por_regras'])}). "
         "Um pedido só conta como lido se, depois de aplicar todas as regras, não sobra no texto "
         "número, nome de mês ou palavra com maiúscula desconhecida.\n",
         "| Campo | Pedidos com o campo | % |", "|---|---:|---:|"]
    for campo in (*CAMPOS, "folha", "data_iso"):
        s.append(f"| {campo} | {n[campo]} | {pct(n[campo])} |")
    s += ["", "Conferência com a análise anterior:\n", "| Item | Esperado | Obtido |", "|---|---:|---:|"]
    s += [f"| {k} | {v} | {n[k]} |" for k, v in ESPERADO.items()]
    s += ["", "## Não lidos pelas regras (vão para o modelo de linguagem)\n"]
    if motivos:
        s += ["| Motivo | Pedidos |", "|---|---:|"] + [f"| {m} | {q} |" for m, q in motivos.most_common()]
    else:
        s.append("Nenhum. Todos os pedidos seguem um dos modelos de frase cobertos pelas regras. "
                 "O caminho para o modelo de linguagem continua existindo para textos novos.")
    return "\n".join(s) + "\n"


def main() -> None:
    pasta = Path(sys.argv[1]) if len(sys.argv) > 1 else PASTA_BASE
    cad = carregar_cadastro(pasta / "centros_de_custo.xlsx")
    pedidos = ler_e_extrair(pasta / "pedidos", cad)
    SAIDA.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(pedidos), SAIDA)
    RELATORIO.write_text(gerar_relatorio(pedidos), encoding="utf-8")
    n = apurar(pedidos)
    print(f"{n['pedidos']} pedidos; lidos por regras: {n['lido_por_regras']}")
    for campo in (*CAMPOS, "folha", "data_iso"):
        print(f"  {campo:22} {n[campo]:5}")
    nao_lidos = [p for p in pedidos if not p["lido_por_regras"]]
    print(f"Não lidos pelas regras: {len(nao_lidos)}")
    for p in nao_lidos[:50]:
        print(f"  {p['id_pedido']} {p['motivos_nao_lido']}: {p['texto']}")
    print(f"-> {SAIDA}\n-> {RELATORIO}")


if __name__ == "__main__":
    main()
