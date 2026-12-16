"""Atualiza a base de pagamentos: lê só arquivo novo ou alterado e republica.

Uso:
    python scripts/atualizar_base.py [pasta] [--do-zero] [--cadastro X.xlsx] [--saida data/processado]

- pasta: onde chegam os arquivos de pagamento. Padrão: variável ENTRADA_PAGAMENTOS ou
  data/base_candidato/comprovantes. Se a pasta tiver uma subpasta comprovantes/ (a base do case),
  usa ela e o centros_de_custo.xlsx ao lado.
- Os arquivos de entrada nunca são movidos nem apagados: o manifesto registra o que foi lido.
- Pode rodar quantas vezes quiser (agendador, chegada de arquivo): sem mudança, não faz nada.
- Trava de execução: duas atualizações não rodam ao mesmo tempo.
- Log em <saida>/logs/atualizar.log.

Código de saída:
    0  tudo ok (base publicada ou sem mudança)
    1  alerta: arquivo novo em quarentena, ou outra atualização já em andamento
    2  base BLOQUEADA: um invariante falhou; a versão anterior continua publicada
"""

import argparse
import logging
import os
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from agente_comprovantes.tratamento.atualizacao import atualizar  # noqa: E402

PASTA_BASE = RAIZ / "data" / "base_candidato"
TRAVA_VENCIDA_S = 2 * 3600  # trava mais velha que isso é de uma execução que morreu


def main(argv: list[str] | None = None) -> int:
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    args.add_argument(
        "pasta", nargs="?", default=os.getenv("ENTRADA_PAGAMENTOS", PASTA_BASE / "comprovantes")
    )
    args.add_argument("--cadastro", default=os.getenv("CADASTRO"))
    args.add_argument("--saida", default=os.getenv("PASTA_PROCESSADO", RAIZ / "data" / "processado"))
    args.add_argument("--do-zero", action="store_true", help="ignora o cache e relê todos os arquivos")
    a = args.parse_args(argv)

    entrada = Path(a.pasta)
    if (entrada / "comprovantes").is_dir():
        entrada, cadastro_padrao = entrada / "comprovantes", entrada / "centros_de_custo.xlsx"
    else:
        cadastro_padrao = PASTA_BASE / "centros_de_custo.xlsx"
    cadastro = Path(a.cadastro or cadastro_padrao)
    saida = Path(a.saida)
    if not entrada.is_dir() or not cadastro.is_file():
        print(f"ERRO: pasta de entrada ({entrada}) ou cadastro ({cadastro}) não encontrados. Veja o README.")
        return 2

    saida.mkdir(parents=True, exist_ok=True)
    log = _configurar_log(saida / "logs" / "atualizar.log")
    trava = saida / ".atualizar.trava"
    if not _pegar_trava(trava, log):
        log.warning("outra atualização está em andamento (%s); nada feito", trava)
        return 1
    try:
        log.info("início: entrada=%s cadastro=%s do_zero=%s", entrada, cadastro, a.do_zero)
        # a cópia em docs/ (entregável do case) só sai da base padrão, nunca de outra pasta de saída
        padrao = saida.resolve() == (RAIZ / "data" / "processado").resolve()
        relatorio_docs = RAIZ / "docs" / "qualidade_dados.md" if padrao else None
        r = atualizar(entrada, cadastro, saida, do_zero=a.do_zero, relatorio_extra=relatorio_docs)
    finally:
        trava.unlink(missing_ok=True)

    print(
        f"\n{r.situacao.upper()} — versão {r.versao.get('versao_base')} · lidos agora: {r.lidos_agora} · "
        f"reaproveitados: {r.reaproveitados} · {r.segundos:.1f} s"
    )
    if r.versao.get("contagens"):
        c = r.versao["contagens"]
        print(
            f"{c['registros']} registros, {c['pagamentos']} pagamentos ({c['confiaveis']} confiáveis); "
            f"pagamentos até {r.versao.get('pagamentos_ate')}"
        )
    for m in r.removidos:
        print(f"SAIU DA BASE: {m['caminho']}")
    for m in r.quarentena_nova:
        print(f"ATENÇÃO — QUARENTENA: {m['caminho']}: {m['motivo']}")
    for f in r.falhas:
        print(f"BLOQUEADA — invariante falhou: {f}")
    print(f"Log: {saida / 'logs' / 'atualizar.log'}")
    return r.codigo


def _configurar_log(caminho: Path) -> logging.Logger:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    raiz = logging.getLogger("agente_comprovantes")
    raiz.setLevel(logging.INFO)
    if not raiz.handlers:
        arquivo = logging.FileHandler(caminho, encoding="utf-8")
        arquivo.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        raiz.addHandler(arquivo)
        tela = logging.StreamHandler()
        tela.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
        raiz.addHandler(tela)
    return raiz


def _pegar_trava(trava: Path, log: logging.Logger) -> bool:
    """Cria o arquivo de trava de forma exclusiva. Trava vencida (execução que morreu) é retomada."""
    for _ in range(2):
        try:
            fd = os.open(trava, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            idade = time.time() - trava.stat().st_mtime
            if idade < TRAVA_VENCIDA_S:
                return False
            log.warning("trava vencida (%.0f min), de uma execução que não terminou: retomando", idade / 60)
            trava.unlink(missing_ok=True)
            continue
        with os.fdopen(fd, "w") as f:
            f.write(f"pid={os.getpid()} inicio={time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        return True
    return False


if __name__ == "__main__":
    sys.exit(main())
