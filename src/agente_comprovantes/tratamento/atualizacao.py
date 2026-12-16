"""Carga incremental da base de pagamentos, com manifesto, quarentena, invariantes e versão.

Regra de ouro: adicionar arquivos aos poucos dá EXATAMENTE o mesmo resultado que montar tudo
de uma vez. Por isso o incremental é só a LEITURA:

1. Manifesto: cada arquivo da pasta de entrada vira uma linha (caminho, sha256, tamanho, formato,
   registros, problemas de leitura, situação, data da leitura).
   - arquivo novo ou com hash diferente: é lido, e os registros brutos vão para o cache
     (data/processado/lidos/<sha256>.<versão do leitor>.parquet);
   - arquivo igual: o cache é reaproveitado, sem reler;
   - arquivo que sumiu: sai da base e fica registrado no relatório;
   - mesmo conteúdo com outro nome: entra uma vez só (vale o primeiro caminho em ordem alfabética).
2. Quarentena: extensão ou layout não reconhecido, arquivo ilegível ou sem nenhum registro
   aproveitável. Não entra na base, mas aparece no relatório (nada some em silêncio).
   Arquivo cortado no meio (XML truncado) é leitura PARCIAL, não quarentena.
3. Montagem: padronização, deduplicação e marcas rodam sempre sobre todos os registros
   (base.montar_base), na ordem dos caminhos. É o mesmo caminho da carga completa.
4. Invariantes: se falharem, a base nova NÃO substitui a anterior (fica em _bloqueada/).
5. Publicação: tudo é gravado numa pasta temporária e trocado no fim, arquivo a arquivo com
   os.replace (atômico), com o versao.json por último. Quem consulta a base confere o
   versao.json, então nunca vê uma versão pela metade anunciada como pronta.
"""

import hashlib
import json
import logging
import os
import shutil
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from datetime import time as hora
from pathlib import Path, PurePath

import pyarrow as pa
import pyarrow.parquet as pq

from . import relatorio
from .base import MARCAS_IMPEDITIVAS, ResultadoBase, _onde, montar_base
from .cadastro import carregar_cadastro
from .ingestao import LEITORES
from .ingestao.comum import Leitura
from .normalizacao import normalizar_protocolo

log = logging.getLogger("agente_comprovantes.tratamento.atualizacao")

PACOTE = Path(__file__).parent
# Arquivos de sistema que aparecem em pastas compartilhadas: nem lidos, nem quarentena.
IGNORADOS = {"desktop.ini", "thumbs.db", ".ds_store"}
# Ocorrências de leitura que significam conteúdo perdido (o arquivo vira "parcial").
PERDAS = {"bloco_incompleto_descartado"}
SAIDAS = ("registros.parquet", "pagamentos.parquet", "manifesto.parquet", "qualidade_dados.md")


def _hash_de_arquivos(caminhos) -> str:
    h = hashlib.sha256()
    for c in sorted(caminhos):
        h.update(c.relative_to(PACOTE).as_posix().encode())
        h.update(c.read_bytes())
    return h.hexdigest()[:12]


# Mudou o código do leitor -> o cache de leitura não vale mais (relê tudo).
VERSAO_LEITOR = _hash_de_arquivos([*PACOTE.glob("ingestao/*.py"), PACOTE / "normalizacao.py"])
# Mudou o código da montagem -> republica mesmo sem arquivo novo.
VERSAO_CODIGO = _hash_de_arquivos(
    [*PACOTE.glob("ingestao/*.py"), *(PACOTE / n for n in ("normalizacao.py", "base.py", "cadastro.py"))]
)


@dataclass
class ResultadoAtualizacao:
    codigo: int  # 0 ok, 1 alerta (quarentena nova), 2 base bloqueada
    situacao: str  # publicada, sem_mudanca, bloqueada
    versao: dict = field(default_factory=dict)
    lidos_agora: int = 0
    reaproveitados: int = 0
    quarentena_nova: list[dict] = field(default_factory=list)
    removidos: list[dict] = field(default_factory=list)
    falhas: list[str] = field(default_factory=list)
    segundos: float = 0.0


# ================================================================ 1. manifesto e leitura


def sha256(caminho: Path) -> str:
    with open(caminho, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def listar_arquivos(entrada: Path) -> list[tuple[str, Path]]:
    """(caminho relativo, caminho) de todos os arquivos, em ordem estável."""
    arquivos = []
    for caminho in Path(entrada).rglob("*"):
        if not caminho.is_file():
            continue
        nome = caminho.name.lower()
        if nome in IGNORADOS or nome.startswith((".", "~$")):
            continue
        arquivos.append((caminho.relative_to(entrada).as_posix(), caminho))
    return sorted(arquivos, key=lambda a: PurePath(a[0]))


def ler_entrada(
    entrada: Path, pasta_lidos: Path | None, anterior: dict[str, dict], do_zero: bool = False
) -> tuple[list[dict], dict[str, Leitura], Counter]:
    """Monta o manifesto. Lê só o que é novo ou mudou (ou tudo, se do_zero/sem cache).

    Devolve (linhas do manifesto, leituras já em memória por caminho, estatística).
    Leituras de arquivos reaproveitados NÃO são carregadas aqui: só se a base for remontada.
    """
    agora = datetime.now().isoformat(timespec="seconds")
    arquivos = listar_arquivos(entrada)
    hashes = {rel: sha256(caminho) for rel, caminho in arquivos}
    primeiro_com_hash = {}
    for rel, _ in arquivos:
        primeiro_com_hash.setdefault(hashes[rel], rel)

    manifesto, em_memoria, estat = [], {}, Counter()
    for rel, caminho in arquivos:
        sha = hashes[rel]
        linha = {
            "caminho": rel,
            "nome": caminho.name,
            "sha256": sha,
            "tamanho": caminho.stat().st_size,
            "formato": caminho.suffix.lower().lstrip(".") or "?",
            "registros": 0,
            "problemas": "{}",
            "situacao": "ok",
            "motivo": None,
            "duplicado_de": None,
            "lido_em": agora,
            "versao_leitor": VERSAO_LEITOR,
        }
        prev = anterior.get(rel)
        mesmo = prev is not None and prev["sha256"] == sha and prev["versao_leitor"] == VERSAO_LEITOR
        if mesmo and not do_zero:
            linha["lido_em"] = prev["lido_em"]

        if primeiro_com_hash[sha] != rel:
            linha.update(
                situacao="duplicado",
                duplicado_de=primeiro_com_hash[sha],
                motivo=f"mesmo conteúdo de {primeiro_com_hash[sha]}",
            )
            manifesto.append(linha)
            continue
        leitor = LEITORES.get(caminho.suffix.lower())
        if leitor is None:
            linha.update(
                situacao="quarentena", motivo=f"extensão não reconhecida ({caminho.suffix or 'sem'})"
            )
            manifesto.append(linha)
            continue

        cache = pasta_lidos / f"{sha}.{VERSAO_LEITOR}.parquet" if pasta_lidos else None
        veredito_valido = prev is not None and prev["situacao"] in ("ok", "parcial", "quarentena")
        if (
            mesmo
            and veredito_valido
            and not do_zero
            and (prev["situacao"] == "quarentena" or (cache and cache.exists()))
        ):
            # nada mudou: reaproveita o veredito e o cache, sem reler
            linha.update({k: prev[k] for k in ("formato", "registros", "problemas", "situacao", "motivo")})
            estat["reaproveitados"] += 1
            manifesto.append(linha)
            continue
        if not do_zero and cache and cache.exists():
            leitura = carregar_cache(cache, caminho.name)  # mesmo conteúdo com outro nome
            estat["reaproveitados"] += 1
        else:
            try:
                leitura = leitor(caminho)
            except Exception as e:  # noqa: BLE001 — qualquer falha do leitor = arquivo ilegível
                linha.update(situacao="quarentena", motivo=f"arquivo ilegível: {type(e).__name__}: {e}")
                estat["lidos_agora"] += 1
                manifesto.append(linha)
                continue
            estat["lidos_agora"] += 1
            if cache:
                gravar_cache(cache, leitura)
        linha.update(_classificar(leitura))
        if linha["situacao"] != "quarentena":
            em_memoria[rel] = leitura
        manifesto.append(linha)
    return manifesto, em_memoria, estat


def _classificar(leitura: Leitura) -> dict:
    formatos = sorted({r["formato"] for r in leitura.registros})
    info = {
        "registros": len(leitura.registros),
        "problemas": json.dumps(dict(sorted(leitura.ocorrencias.items())), ensure_ascii=False),
        "formato": ",".join(formatos) or None,
    }
    if not leitura.registros:
        return {
            **info,
            "situacao": "quarentena",
            "motivo": "nenhum registro encontrado (layout não reconhecido)",
        }
    if not any(normalizar_protocolo(r["brutos"].get("protocolo"))[0] for r in leitura.registros):
        return {
            **info,
            "situacao": "quarentena",
            "motivo": "nenhum registro aproveitável (nenhum protocolo válido)",
        }
    perdidos = sum(leitura.ocorrencias[k] for k in PERDAS)
    if perdidos:
        return {
            **info,
            "situacao": "parcial",
            "motivo": f"{perdidos} bloco(s) cortado(s) no fim, descartado(s)",
        }
    return {**info, "situacao": "ok", "motivo": None}


# ---------------------------------------------------------------- cache de leitura


def _para_json(v):
    """Preserva o tipo de datas/horas do Excel (a padronização depende dele)."""
    if isinstance(v, datetime):
        return {"__datetime__": v.isoformat()}
    if isinstance(v, date):
        return {"__date__": v.isoformat()}
    if isinstance(v, hora):
        return {"__time__": v.isoformat()}
    raise TypeError(f"tipo não previsto no cache: {type(v)}")


def _de_json(d: dict):
    if "__datetime__" in d:
        return datetime.fromisoformat(d["__datetime__"])
    if "__date__" in d:
        return date.fromisoformat(d["__date__"])
    if "__time__" in d:
        return hora.fromisoformat(d["__time__"])
    return d


def gravar_cache(caminho: Path, leitura: Leitura) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    linhas = [("ocorrencias", dict(leitura.ocorrencias))]
    linhas += [("registro", r) for r in leitura.registros]
    linhas += [("rodape", r) for r in leitura.rodapes]
    tabela = pa.table(
        {
            "tipo": [t for t, _ in linhas],
            "conteudo": [json.dumps(c, ensure_ascii=False, default=_para_json) for _, c in linhas],
        }
    )
    temporario = caminho.with_suffix(".tmp")
    pq.write_table(tabela, temporario)
    os.replace(temporario, caminho)


def carregar_cache(caminho: Path, nome: str) -> Leitura:
    """Recarrega a leitura. O nome do arquivo vem do caminho atual (pode ter sido renomeado)."""
    tabela = pq.read_table(caminho).to_pydict()
    leitura = Leitura()
    for tipo, conteudo in zip(tabela["tipo"], tabela["conteudo"], strict=True):
        dado = json.loads(conteudo, object_hook=_de_json)
        if tipo == "ocorrencias":
            leitura.ocorrencias.update(dado)
        elif tipo == "registro":
            leitura.registros.append({**dado, "arquivo": nome})
        else:
            leitura.rodapes.append({**dado, "arquivo": nome})
    return leitura


# ================================================================ 2. invariantes


def verificar_invariantes(r: ResultadoBase, manifesto: list[dict], rodapes_lidos: int) -> list[dict]:
    """Regras que valem para QUALQUER base. Se uma falhar, a base não é publicada."""
    resultado = []

    esperados = sum(m["registros"] for m in manifesto if m["situacao"] in ("ok", "parcial"))
    representados = Counter()
    for p in r.pagamentos:
        representados[_onde(p)] += 1
        representados.update(p["copias"])
    lidos = Counter(_onde(x) for x in r.registros)
    faltando = lidos - representados
    sobrando = representados - lidos
    ok = len(r.registros) == esperados and not faltando and not sobrando
    resultado.append(
        {
            "nome": "nenhum registro some",
            "ok": ok,
            "detalhe": f"{len(r.registros)} registros na base, {esperados} lidos dos arquivos aceitos; "
            f"{sum(faltando.values())} sem pagamento, {sum(sobrando.values())} pagamentos sem registro",
        }
    )

    repetidos = [
        p for p, n in Counter(p["protocolo"] for p in r.pagamentos if p["protocolo"]).items() if n > 1
    ]
    resultado.append(
        {
            "nome": "um protocolo aparece uma única vez em pagamentos",
            "ok": not repetidos,
            "detalhe": f"{len(repetidos)} protocolos repetidos"
            + (f" (ex.: {repetidos[:3]})" if repetidos else ""),
        }
    )

    sem_conferencia = [x for x in r.rodapes if "bate" not in x]
    divergentes = sum(1 for x in r.rodapes if not x.get("bate"))
    resultado.append(
        {
            "nome": "rodapés conferidos e divergências listadas",
            "ok": len(r.rodapes) == rodapes_lidos and not sem_conferencia,
            "detalhe": f"{len(r.rodapes)} de {rodapes_lidos} rodapés conferidos; {divergentes} divergentes "
            "(listados no relatório)",
        }
    )

    arriscados = [
        p
        for p in r.pagamentos
        if p["confiavel"] and (not p["protocolo"] or set(p["marcas"]) & MARCAS_IMPEDITIVAS)
    ]
    resultado.append(
        {
            "nome": "nenhum envio possível de pagamento não confiável",
            "ok": not arriscados,
            "detalhe": f"{len(arriscados)} pagamentos confiáveis com marca impeditiva ou sem protocolo",
        }
    )
    return resultado


# ================================================================ 3. versão


def calcular_versao(manifesto: list[dict], cadastro_sha: str) -> str:
    """Hash dos hashes dos arquivos que entram na base + hash do cadastro."""
    h = hashlib.sha256()
    for m in manifesto:
        if m["situacao"] in ("ok", "parcial"):
            h.update(f"{m['caminho']}:{m['sha256']}\n".encode())
    h.update(f"cadastro:{cadastro_sha}".encode())
    return h.hexdigest()[:16]


def ler_versao(pasta_saida: Path) -> dict | None:
    caminho = Path(pasta_saida) / "versao.json"
    try:
        return json.loads(caminho.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return None


# ================================================================ 4. tudo junto


def ler_tudo(entrada: Path, cadastro: Path) -> ResultadoBase:
    """Carga completa em memória, sem cache e sem gravar nada (usada por base.construir_base)."""
    manifesto, leituras, _ = ler_entrada(entrada, None, {}, do_zero=True)
    ordem = [(m["nome"], leituras[m["caminho"]]) for m in manifesto if m["caminho"] in leituras]
    return montar_base(ordem, carregar_cadastro(cadastro))


def atualizar(
    entrada: Path,
    cadastro: Path,
    pasta_saida: Path,
    do_zero: bool = False,
    relatorio_extra: Path | None = None,
) -> ResultadoAtualizacao:
    """Atualiza a base publicada em `pasta_saida`. Pode rodar quantas vezes quiser."""
    inicio = time.perf_counter()
    entrada, cadastro, pasta_saida = Path(entrada), Path(cadastro), Path(pasta_saida)
    pasta_saida.mkdir(parents=True, exist_ok=True)
    pasta_lidos = pasta_saida / "lidos"

    anterior = _ler_manifesto(pasta_saida / "manifesto.parquet")
    manifesto, em_memoria, estat = ler_entrada(entrada, pasta_lidos, anterior, do_zero)
    cadastro_sha = sha256(cadastro)
    publicada = ler_versao(pasta_saida)

    atuais = {m["caminho"] for m in manifesto}
    removidos = [m for c, m in anterior.items() if c not in atuais]
    quarentena_nova = [
        m
        for m in manifesto
        if m["situacao"] == "quarentena"
        and not (
            m["caminho"] in anterior
            and anterior[m["caminho"]]["sha256"] == m["sha256"]
            and anterior[m["caminho"]]["situacao"] == "quarentena"
        )
    ]
    for m in removidos:
        log.warning("arquivo saiu da pasta de entrada e sai da base: %s", m["caminho"])
    for m in quarentena_nova:
        log.warning("QUARENTENA: %s — %s", m["caminho"], m["motivo"])

    base = ResultadoAtualizacao(
        codigo=1 if quarentena_nova else 0,
        situacao="",
        lidos_agora=estat["lidos_agora"],
        reaproveitados=estat["reaproveitados"],
        quarentena_nova=quarentena_nova,
        removidos=removidos,
    )

    sem_mudanca = (
        not do_zero
        and publicada is not None
        and publicada.get("versao_codigo") == VERSAO_CODIGO
        and publicada.get("cadastro_sha256") == cadastro_sha
        and all((pasta_saida / s).exists() for s in SAIDAS)
        and _assinatura(manifesto) == _assinatura(anterior.values())
    )
    if sem_mudanca:
        base.situacao, base.versao = "sem_mudanca", publicada
        base.segundos = time.perf_counter() - inicio
        log.info(
            "sem mudança: versão %s continua publicada (%.1f s)", publicada["versao_base"], base.segundos
        )
        return base

    # ---- monta a base inteira (o incremental foi só a leitura)
    cad = carregar_cadastro(cadastro)
    ordem = []
    for m in manifesto:
        if m["situacao"] not in ("ok", "parcial"):
            continue
        leitura = em_memoria.get(m["caminho"]) or carregar_cache(
            pasta_lidos / f"{m['sha256']}.{VERSAO_LEITOR}.parquet", m["nome"]
        )
        ordem.append((m["nome"], leitura))
    resultado = montar_base(ordem, cad)
    invariantes = verificar_invariantes(resultado, manifesto, sum(len(lt.rodapes) for _, lt in ordem))
    falhas = [i["nome"] + ": " + i["detalhe"] for i in invariantes if not i["ok"]]

    datas = [p["data"] for p in resultado.pagamentos if p["data"]]
    versao = {
        "versao_base": calcular_versao(manifesto, cadastro_sha),
        "atualizada_em": datetime.now().isoformat(timespec="seconds"),
        "pagamentos_ate": max(datas).isoformat() if datas else None,
        "cadastro": str(cadastro.resolve()),
        "cadastro_sha256": cadastro_sha,
        "versao_codigo": VERSAO_CODIGO,
        "contagens": {
            "arquivos": len(manifesto),
            "arquivos_na_base": len(ordem),
            "quarentena": sum(m["situacao"] == "quarentena" for m in manifesto),
            "registros": len(resultado.registros),
            "pagamentos": len(resultado.pagamentos),
            "confiaveis": sum(p["confiavel"] for p in resultado.pagamentos),
        },
    }
    texto = relatorio.gerar(
        resultado, manifesto, invariantes, removidos, versao, time.perf_counter() - inicio
    )

    # ---- grava numa pasta temporária; só troca se os invariantes passarem
    temporaria = pasta_saida / "_nova"
    shutil.rmtree(temporaria, ignore_errors=True)
    temporaria.mkdir()
    _gravar_parquet(resultado.registros, temporaria / "registros.parquet")
    _gravar_parquet(resultado.pagamentos, temporaria / "pagamentos.parquet")
    _gravar_parquet(manifesto, temporaria / "manifesto.parquet")
    (temporaria / "qualidade_dados.md").write_text(texto, encoding="utf-8")
    (temporaria / "versao.json").write_text(
        json.dumps(versao, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    if falhas:
        bloqueada = pasta_saida / "_bloqueada"
        shutil.rmtree(bloqueada, ignore_errors=True)
        os.replace(temporaria, bloqueada)
        for f in falhas:
            log.error("INVARIANTE FALHOU: %s", f)
        log.error("base BLOQUEADA: a versão anterior continua publicada; a nova está em %s", bloqueada)
        base.codigo, base.situacao, base.falhas, base.versao = 2, "bloqueada", falhas, versao
        base.segundos = time.perf_counter() - inicio
        return base

    for nome in (*SAIDAS, "versao.json"):  # versao.json por último: é o sinal de "pronta"
        os.replace(temporaria / nome, pasta_saida / nome)
    shutil.rmtree(temporaria, ignore_errors=True)
    shutil.rmtree(pasta_saida / "_bloqueada", ignore_errors=True)
    _limpar_cache(pasta_lidos, manifesto)
    if relatorio_extra:
        relatorio_extra.write_text(texto, encoding="utf-8")

    base.situacao, base.versao = "publicada", versao
    base.segundos = time.perf_counter() - inicio
    log.info(
        "base publicada: versão %s, %d pagamentos (%d confiáveis), %.1f s",
        versao["versao_base"],
        versao["contagens"]["pagamentos"],
        versao["contagens"]["confiaveis"],
        base.segundos,
    )
    return base


def _assinatura(manifesto) -> set:
    return {(m["caminho"], m["sha256"], m["situacao"], m["versao_leitor"]) for m in manifesto}


def _ler_manifesto(caminho: Path) -> dict[str, dict]:
    if not caminho.exists():
        return {}
    return {m["caminho"]: m for m in pq.read_table(caminho).to_pylist()}


def _gravar_parquet(linhas: list[dict], caminho: Path) -> None:
    pq.write_table(pa.Table.from_pylist(linhas), caminho)


def _limpar_cache(pasta_lidos: Path, manifesto: list[dict]) -> None:
    """Apaga do cache o que nenhum arquivo atual usa (arquivo removido ou leitor antigo)."""
    if not pasta_lidos.exists():
        return
    usados = {f"{m['sha256']}.{VERSAO_LEITOR}.parquet" for m in manifesto}
    for c in pasta_lidos.glob("*.parquet"):
        if c.name not in usados:
            c.unlink(missing_ok=True)
