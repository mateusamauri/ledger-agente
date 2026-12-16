"""Roda o agente nos 8.000 pedidos e gera as saídas (modo em lote do case).

Uso:
    python scripts/rodar_agente.py --modelo claude-haiku-5-5 [--paralelo 8]
                                   [--refazer-falhas] [--reprocessar-versao-antiga]
    python scripts/rodar_agente.py --so-montar     (refaz o predicoes.csv dos rastros, sem API)

- Concorrência moderada (padrão: 8 pedidos ao mesmo tempo).
- Retomável: cada pedido atendido vira uma linha em saida/rastros.jsonl, gravada na hora,
  com a versão da base usada (versao_base). Rodou de novo: pedidos já decididos são pulados e
  pedidos novos são processados.
  --refazer-falhas: refaz os que terminaram em "falha do agente".
  --reprocessar-versao-antiga: refaz os decididos com outra versão da base.
- Todos os 8.000 pedidos entram (o README da base pede "todos os 8.000"), inclusive os 200 de
  treino; a avaliação contra o gabarito continua em scripts/avaliar.py.
- No fim:
    saida/predicoes.csv     Id_pedido, acao, Protocolo, Arquivo, Justificativa, resposta_rascunho
                            (cabeçalho exatamente como no enunciado do site do case). Justificativa
                            vazia do modelo é preenchida pelo código a partir do rastro. A
                            resposta_rascunho é remontada pelo código na montagem, a partir da
                            decisão (ação e pagamento): texto mudou no código, o arquivo acompanha
                            sem chamar o modelo de novo (--so-montar).
    saida/divergencias.csv  onde o agente e o decisor por regras discordam (fila de revisão humana)
    saida/execucoes.jsonl   resumo desta execução; alerta se a proporção de escalar ou de
                            divergências mudou mais de 10 pontos em relação à execução anterior
"""

import argparse
import csv
import json
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from agente_comprovantes.agente.agente import RESTO_DE_MARCACAO, decidir_com_agente, limpar_marcacao  # noqa: E402
from agente_comprovantes.agente.ferramentas import AREAS_FOLHA, Ferramentas  # noqa: E402
from agente_comprovantes.agente.llm import criar_cliente  # noqa: E402
from agente_comprovantes.agente.pedidos import extrair, ler_pedidos  # noqa: E402
from agente_comprovantes.agente.politica import (  # noqa: E402
    ENVIAR,
    ESCALAR,
    PEDIR,
    decidir_por_regras,
    identificar_do_pedido,
    resposta_de_escalar,
    texto_de_pedir,
)
from agente_comprovantes.agente.resposta import rascunho_enviar  # noqa: E402
from agente_comprovantes.chat import resumir  # noqa: E402
from agente_comprovantes.tratamento.cadastro import carregar_cadastro  # noqa: E402

PASTA_BASE = RAIZ / "data" / "base_candidato"
PAGAMENTOS = RAIZ / "data" / "processado" / "pagamentos.parquet"
SAIDA = RAIZ / "saida"
# cabeçalho exigido pelo enunciado do site do case (ordem e grafia exatas); o README da base usa
# minúsculas, mas o entregável segue o site
COLUNAS_PREDICAO = ["Id_pedido", "acao", "Protocolo", "Arquivo", "Justificativa", "resposta_rascunho"]
# de onde vem cada coluna na decisão
CAMPO_DA_DECISAO = dict(zip(COLUNAS_PREDICAO, ["id_pedido", "acao", "protocolo", "arquivo", "justificativa",
                                               "resposta_rascunho"], strict=True))
MAX_PROTOCOLOS_LISTADOS = 6  # como no CSV de treino: os 6 primeiros e " | ..."
LIMIAR_DERIVA_PP = 10.0  # mudança, em pontos percentuais, que dispara o alerta
MIN_PEDIDOS_DERIVA = 30  # com menos pedidos que isso a proporção é ruído; não compara


def ler_rastros(caminho: Path, refazer_falhas: bool = False, descartar=None) -> dict[str, dict]:
    """Rastros já gravados, por id_pedido. Linha cortada no fim (queda no meio da escrita) é ignorada.
    `descartar(rastro) -> bool` tira do arquivo os que devem ser refeitos."""
    if not caminho.exists():
        return {}
    feitos = {}
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        try:
            r = json.loads(linha)
        except json.JSONDecodeError:
            continue
        feitos[r["id_pedido"]] = r
    if refazer_falhas:
        feitos = {i: r for i, r in feitos.items() if not r["falha"]}
    if descartar:
        feitos = {i: r for i, r in feitos.items() if not descartar(r)}
    # regrava limpo (sem linha cortada, sem duplicata, sem as falhas a refazer)
    with open(caminho, "w", encoding="utf-8") as f:
        for r in feitos.values():
            f.write(json.dumps(r, ensure_ascii=False, default=str) + "\n")
    return feitos


def pendentes_de(ids: list[str], feitos: dict[str, dict]) -> list[str]:
    """Pedidos que ainda não têm decisão (os novos e os descartados para refazer)."""
    return [i for i in ids if i not in feitos]


def rodar(pendentes: list[dict], ferr, cliente, caminho: Path, paralelo: int) -> list[dict]:
    """Decide os pendentes e grava cada rastro assim que fica pronto. Devolve os rastros desta execução."""
    trava_arquivo = threading.Lock()
    feitos_agora = []
    inicio = time.perf_counter()
    with open(caminho, "a", encoding="utf-8") as saida, ThreadPoolExecutor(paralelo) as pool:
        futuros = [pool.submit(decidir_com_agente, p, ferr, cliente) for p in pendentes]
        for n, futuro in enumerate(as_completed(futuros), 1):
            rastro = futuro.result()["rastro"]
            feitos_agora.append(rastro)
            with trava_arquivo:
                saida.write(json.dumps(rastro, ensure_ascii=False, default=str) + "\n")
                saida.flush()
            if n % 100 == 0 or n == len(pendentes):
                print(f"  {n}/{len(pendentes)} em {time.perf_counter() - inicio:.0f} s")
    return feitos_agora


def justificativa_do_rastro(rastro: dict) -> str:
    """A justificativa da decisão; se o modelo a deixou vazia, uma montada pelo código a partir da
    última ferramenta chamada antes de registrar_decisao (o motivo que o rastro registra).

    Restos de marcação ('...</justificativa><parameter name="resposta">...') são cortados no
    primeiro resto; o "Critério: ..." que o código acrescentou no fim de um envio é mantido."""
    texto = (rastro["decisao_final"].get("justificativa") or "").strip()
    if RESTO_DE_MARCACAO.search(texto):
        criterio = ((rastro.get("decisao_do_modelo") or {}).get("criterio") or "").strip()
        sufixo = f"Critério: {criterio}"
        if criterio and texto.endswith(sufixo):
            criterio_limpo = limpar_marcacao(criterio)
            texto = limpar_marcacao(texto[: -len(sufixo)])
            texto = f"{texto} Critério: {criterio_limpo}".strip() if criterio_limpo else texto
        else:
            texto = limpar_marcacao(texto)
    if texto:
        return texto
    acao = rastro["decisao_final"]["acao"]
    chamadas = [c for c in rastro.get("chamadas") or [] if c["ferramenta"] != "registrar_decisao"]
    if not chamadas:
        return f"Justificativa preenchida pelo código: {acao} sem justificativa nem ferramentas."
    c = chamadas[-1]
    args = json.dumps(c["argumentos"], ensure_ascii=False)
    return (
        f"Justificativa preenchida pelo código a partir do rastro (o modelo a deixou vazia): {acao} "
        f"após {c['ferramenta']}({args}) -> {resumir(c['ferramenta'], c['resposta'], c['erro'])}."
    )


def texto_do_codigo(pedido: dict, decisao: dict, ferr) -> str:
    """O texto ao solicitante, montado pelo código a partir da decisão (como no agente): envio do
    pagamento da base; pedir pelo que falta no pedido; escalar pela lista fechada de motivos."""
    solicitante = ferr.consultar_solicitante(pedido["id_pedido"])
    nome = solicitante["nome"] if solicitante else ""
    if decisao["acao"] == ENVIAR:
        pags = ferr.buscar_pagamentos(protocolo=decisao["protocolo"])
        pag = next((p for p in pags if p["arquivo"] == decisao["arquivo"]), None)
        return rascunho_enviar(nome, pag) if pag and nome else decisao["resposta_rascunho"]
    if decisao["acao"] == PEDIR:
        return texto_de_pedir(pedido, nome, ferr)
    return resposta_de_escalar(pedido, solicitante, ferr)


def candidatos_do_pedido(pedido: dict, ferr) -> list[dict]:
    """Os pagamentos que a busca acha com os filtros do pedido (os mesmos do decisor por regras).
    Vazio se o fornecedor não foi identificado com confiança alta."""
    if pedido["folha"]:
        return ferr.buscar_pagamentos(folha=True, mes=pedido["mes"], valor_exato=pedido["valor_exato"])
    if pedido.get("protocolo"):
        return ferr.buscar_pagamentos(protocolo=pedido["protocolo"])
    ident = identificar_do_pedido(pedido, ferr)
    if ident["confianca"] != "alta":
        return []
    return ferr.buscar_pagamentos(
        ident["candidatos"][0]["cnpj"],
        data=pedido["data"],
        mes=None if pedido["data"] else pedido["mes"],
        valor_exato=pedido["valor_exato"],
        valor_aproximado=pedido["valor_aproximado"],
        tolerancia=pedido["valor_aproximado_tolerancia"],
        forma=pedido["forma"],
    )


def referencias_do_padrao(pedido: dict, acao: str, ferr) -> tuple[str, str]:
    """Protocolo e Arquivo fora do enviar, no padrão do CSV de treino (só nas colunas do arquivo;
    o texto ao solicitante continua neutro):
    - escalar com um pagamento confiável encontrado que a área não pode receber (outra área ou
      folha): o protocolo e o arquivo dele;
    - pedir_informacao com 2 ou mais pagamentos possíveis e algum filtro além do fornecedor: os
      protocolos candidatos separados por " | " (os 6 primeiros e "..."), Arquivo vazio;
    - o resto (nada encontrado, só o fornecedor citado, registro não confiável): vazio."""
    pedido = {**pedido, **extrair(pedido["texto"])}
    if acao not in (ESCALAR, PEDIR):
        return "", ""
    solicitante = ferr.consultar_solicitante(pedido["id_pedido"])
    if solicitante is None:
        return "", ""
    area = solicitante["area"]
    candidatos = candidatos_do_pedido(pedido, ferr)
    if acao == ESCALAR:
        if len(candidatos) != 1 or not candidatos[0]["confiavel"]:
            return "", ""
        pag = candidatos[0]
        folha_negada = pedido["folha"] and area not in AREAS_FOLHA
        if folha_negada or not ferr.checar_permissao(area, pag)["permitido"]:
            return pag["protocolo"] or "", pag["arquivo"] or ""
        return "", ""
    filtros = ("data", "mes", "valor_exato", "valor_aproximado", "forma")
    protocolos = sorted(c["protocolo"] for c in candidatos if c["protocolo"])
    if len(candidatos) < 2 or len(protocolos) < 2 or not any(pedido.get(k) for k in filtros):
        return "", ""
    lista = protocolos[:MAX_PROTOCOLOS_LISTADOS]
    if len(protocolos) > MAX_PROTOCOLOS_LISTADOS:
        lista.append("...")
    return " | ".join(lista), ""


def linha_de_predicao(
    id_pedido: str, rastro: dict, texto: str | None = None, pedido: dict | None = None, ferr=None
) -> dict:
    d = {**rastro["decisao_final"], "id_pedido": id_pedido, "justificativa": justificativa_do_rastro(rastro)}
    if texto is not None:
        d["resposta_rascunho"] = texto
    if pedido is not None and ferr is not None and d["acao"] != ENVIAR:
        d["protocolo"], d["arquivo"] = referencias_do_padrao(pedido, d["acao"], ferr)
    return {coluna: d[campo] or "" for coluna, campo in CAMPO_DA_DECISAO.items()}


def gravar_predicoes(
    ids: list[str], rastros: dict[str, dict], caminho: Path | None = None, pedidos=None, ferr=None
) -> Path:
    """Com pedidos e ferr, a resposta_rascunho é remontada pelo código (texto_do_codigo) e, fora do
    enviar, Protocolo e Arquivo seguem o padrão do CSV de treino (referencias_do_padrao)."""
    caminho = caminho or SAIDA / "predicoes.csv"
    with open(caminho, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, COLUNAS_PREDICAO)
        w.writeheader()
        for i in ids:
            texto = texto_do_codigo(pedidos[i], rastros[i]["decisao_final"], ferr) if ferr else None
            pedido = pedidos[i] if ferr else None
            w.writerow(linha_de_predicao(i, rastros[i], texto, pedido, ferr))
    return caminho


def decidir_com_regras(pedidos: dict, ids: list[str], ferr) -> dict[str, dict]:
    return {i: decidir_por_regras({**pedidos[i], **extrair(pedidos[i]["texto"])}, ferr) for i in ids}


def diverge(ia: dict, regras: dict) -> bool:
    return (ia["acao"], ia["protocolo"]) != (regras["acao"], regras["protocolo"])


def gravar_divergencias(
    pedidos: dict, ids: list[str], rastros: dict[str, dict], regras_por_id: dict[str, dict]
) -> tuple[Path, int]:
    caminho = SAIDA / "divergencias.csv"
    n = 0
    with open(caminho, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "id_pedido",
                "area",
                "texto",
                "tipo",
                "acao_agente",
                "protocolo_agente",
                "acao_regras",
                "protocolo_regras",
                "justificativa_agente",
                "justificativa_regras",
                "trava_acionada",
                "versao_base",
            ]
        )
        for i in ids:
            p = pedidos[i]
            ia = rastros[i]["decisao_final"]
            regras = regras_por_id[i]
            if not diverge(ia, regras):
                continue
            n += 1
            tipo = (
                f"agente {ia['acao']} x regras {regras['acao']}"
                if ia["acao"] != regras["acao"]
                else "mesma ação, protocolo diferente"
            )
            w.writerow(
                [
                    i,
                    p["area"],
                    p["texto"],
                    tipo,
                    ia["acao"],
                    ia["protocolo"],
                    regras["acao"],
                    regras["protocolo"],
                    ia["justificativa"],
                    regras["justificativa"],
                    ia["trava_acionada"],
                    rastros[i].get("versao_base"),
                ]
            )
    return caminho, n


def resumo_execucao(
    feitos_agora: list[dict], regras_por_id: dict[str, dict], versao_base: str | None
) -> dict:
    """Sinais de deriva desta execução (só os pedidos decididos agora)."""
    n = len(feitos_agora)
    acoes = Counter(r["decisao_final"]["acao"] for r in feitos_agora)
    divergencias = sum(
        diverge(r["decisao_final"], regras_por_id[r["id_pedido"]])
        for r in feitos_agora
        if r["id_pedido"] in regras_por_id
    )
    return {
        "data": datetime.now().isoformat(timespec="seconds"),
        "versao_base": versao_base,
        "pedidos": n,
        "proporcao": {
            a: round(acoes[a] / n, 4) if n else 0.0 for a in ("enviar", "pedir_informacao", "escalar")
        },
        "travas": sum(r["decisao_final"]["trava_acionada"] for r in feitos_agora),
        "falhas": sum(bool(r["falha"]) for r in feitos_agora),
        "divergencias": divergencias,
        "proporcao_divergencias": round(divergencias / n, 4) if n else 0.0,
        "custo_usd": round(sum(r["custo_usd"] for r in feitos_agora), 4),
    }


def alertas_de_deriva(anterior: dict | None, atual: dict) -> list[str]:
    """Compara com a execução anterior: escalar e divergências não podem pular mais de 10 pp."""
    if not anterior or min(anterior["pedidos"], atual["pedidos"]) < MIN_PEDIDOS_DERIVA:
        return []
    alertas = []
    pares = {
        "escalar": (anterior["proporcao"]["escalar"], atual["proporcao"]["escalar"]),
        "divergências contra as regras": (
            anterior["proporcao_divergencias"],
            atual["proporcao_divergencias"],
        ),
    }
    for nome, (antes, agora) in pares.items():
        if abs(agora - antes) * 100 > LIMIAR_DERIVA_PP:
            alertas.append(
                f"ALERTA DE DERIVA: proporção de {nome} foi de {100 * antes:.1f}% para {100 * agora:.1f}%"
            )
    return alertas


def registrar_execucao(resumo: dict, caminho: Path) -> list[str]:
    anterior = None
    if caminho.exists():
        linhas = [x for x in caminho.read_text(encoding="utf-8").splitlines() if x.strip()]
        anterior = json.loads(linhas[-1]) if linhas else None
    with open(caminho, "a", encoding="utf-8") as f:
        f.write(json.dumps(resumo, ensure_ascii=False) + "\n")
    return alertas_de_deriva(anterior, resumo)


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("--modelo")
    args.add_argument("--so-montar", action="store_true", help="só refaz o predicoes.csv dos rastros")
    args.add_argument("--esforco", default="medium")
    args.add_argument("--paralelo", type=int, default=8)
    args.add_argument("--refazer-falhas", action="store_true")
    args.add_argument("--reprocessar-versao-antiga", action="store_true")
    a = args.parse_args()
    if not a.so_montar and not a.modelo:
        args.error("informe --modelo (ou --so-montar)")

    load_dotenv(RAIZ / ".env")
    cad = carregar_cadastro(PASTA_BASE / "centros_de_custo.xlsx")
    pedidos = {p["id_pedido"]: p for p in ler_pedidos(PASTA_BASE / "pedidos", cad)}
    ferr = Ferramentas(cad, PAGAMENTOS, list(pedidos.values()))
    ferr.conferir_versao()
    versao = ferr.versao_base
    ids = sorted(pedidos)  # os 8.000, inclusive os 200 de treino

    SAIDA.mkdir(exist_ok=True)
    caminho = SAIDA / "rastros.jsonl"
    descartar = (lambda r: r.get("versao_base") != versao) if a.reprocessar_versao_antiga else None
    if a.so_montar:
        rastros = ler_rastros(caminho)
        faltando = [i for i in ids if i not in rastros]
        if faltando:
            print(f"Atenção: {len(faltando)} pedidos sem rastro; rode com --modelo para completar.")
            return
        print(f"Predições (sem API): {gravar_predicoes(ids, rastros, pedidos=pedidos, ferr=ferr)}")
        return
    feitos = ler_rastros(caminho, a.refazer_falhas, descartar)
    pendentes = pendentes_de(ids, feitos)
    print(
        f"Base versão {versao}. {len(ids)} pedidos; {len(feitos)} já decididos; "
        f"{len(pendentes)} a fazer."
    )
    feitos_agora = []
    if pendentes:
        cliente = criar_cliente(a.modelo, esforco=a.esforco)
        feitos_agora = rodar([pedidos[i] for i in pendentes], ferr, cliente, caminho, a.paralelo)

    rastros = ler_rastros(caminho)
    regras_por_id = decidir_com_regras(pedidos, [i for i in ids if i in rastros], ferr)
    resumo = resumo_execucao(feitos_agora, regras_por_id, versao)
    for alerta in registrar_execucao(resumo, SAIDA / "execucoes.jsonl"):
        print(alerta)
    print(
        f"Execução: {resumo['pedidos']} pedidos, proporções {resumo['proporcao']}, "
        f"travas {resumo['travas']}, falhas {resumo['falhas']}, divergências {resumo['divergencias']}, "
        f"US$ {resumo['custo_usd']:.2f}"
    )

    faltando = [i for i in ids if i not in rastros]
    if faltando:
        print(f"Atenção: {len(faltando)} pedidos sem rastro; rode de novo para completar.")
        return
    custo = sum(r["custo_usd"] for r in rastros.values())
    falhas = sum(bool(r["falha"]) for r in rastros.values())
    print(f"Custo total: US$ {custo:.2f} · falhas do agente: {falhas}")
    print(f"Predições: {gravar_predicoes(ids, rastros, pedidos=pedidos, ferr=ferr)}")
    caminho_div, n = gravar_divergencias(pedidos, ids, rastros, regras_por_id)
    print(f"Divergências agente x regras: {n} -> {caminho_div}")


if __name__ == "__main__":
    main()
