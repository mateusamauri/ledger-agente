"""Demonstração: um pagamento de hoje chega à base e o chat já o encontra.

Uso:
    python scripts/demo_dado_novo.py [--pasta DIR]

1. Na primeira vez, monta a base de demonstração (sintética: pessoas, fornecedores e pagamentos
   inventados) numa pasta temporária. Padrão: <temp do sistema>/ledger_demo.
2. Grava na entrada dessa base um arquivo com um pagamento sintético de HOJE.
3. Roda scripts/atualizar_base.py sobre essa pasta (o mesmo comando da operação real).
4. Imprime como abrir o chat nessa base, quem escolher e a frase para colar.

Rodar de novo com o chat aberto gera outro pagamento: a próxima pergunta já usa a base nova,
sem reiniciar o chat. Nunca toca em data/ nem em saida/ do projeto.
"""

import argparse
import random
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))

from agente_comprovantes import demo  # noqa: E402


def pagamento_de_hoje(entrada: Path, hoje: date, sorteio: random.Random) -> tuple[Path, dict]:
    """Grava um arquivo novo com um pagamento de hoje para um fornecedor da demonstração."""
    n = len(list(entrada.glob("novo_*.txt"))) + 1
    cnpj = sorteio.choice([c for c, (_, cc) in demo.FORNECEDORES.items() if cc == "CC-MKT-01"])
    nome, cc = demo.FORNECEDORES[cnpj]
    pag = {
        "protocolo": f"PAG-{hoje.year}-99{n:04d}",
        "data": hoje,
        "valor": round(sorteio.uniform(500, 9500), 2),
        "cnpj": cnpj,
        "cc": cc,
        "forma": "PIX",
        "conta": f"341/{sorteio.randint(1000, 9999)}/{sorteio.randint(10000, 99999)}-{sorteio.randint(0, 9)}",
        "fornecedor": nome,
    }
    arquivo = entrada / f"novo_{hoje:%Y%m%d}_{n:02d}.txt"
    linha = demo.linha_txt(pag["protocolo"], hoje, pag["valor"], cnpj, cc, pag["forma"], pag["conta"])
    demo.gravar_txt(arquivo, [linha])
    return arquivo, pag


def main(argv: list[str] | None = None) -> int:
    args = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    args.add_argument("--pasta", type=Path, default=Path(tempfile.gettempdir()) / "ledger_demo")
    a = args.parse_args(argv)

    pasta = a.pasta.resolve()
    for protegida in (RAIZ / "data", RAIZ / "saida"):
        if pasta == protegida.resolve() or protegida.resolve() in pasta.parents:
            print(f"ERRO: a demonstração não pode usar {protegida} (base real ou saídas oficiais).")
            return 2

    c = demo.caminhos_demo(pasta)
    if not (c["processado"] / "versao.json").is_file():
        print(f"Montando a base de demonstração em {pasta} …", flush=True)
        demo.criar_base_demo(pasta)

    hoje = date.today()
    arquivo, pag = pagamento_de_hoje(c["entrada"], hoje, random.Random())
    print(f"Arquivo novo: {arquivo.name} ({pag['protocolo']}, {demo.valor_br(pag['valor'])})\n", flush=True)

    codigo = subprocess.call(
        [
            sys.executable,
            str(RAIZ / "scripts" / "atualizar_base.py"),
            str(c["entrada"]),
            "--cadastro",
            str(c["cadastro"]),
            "--saida",
            str(c["processado"]),
        ]
    )
    if codigo != 0:
        print(f"\natualizar_base.py saiu com código {codigo}: veja o log acima.")
        return codigo

    print("\n=== Abra o chat nesta base (se ainda não estiver aberto) ===")
    print(
        f'PowerShell: $env:PASTA_PROCESSADO="{c["processado"]}"; $env:PASTA_SAIDA="{c["saida"]}"; '
        "python scripts/servidor.py"
    )
    print(
        f'bash:       PASTA_PROCESSADO="{c["processado"]}" PASTA_SAIDA="{c["saida"]}" '
        "python scripts/servidor.py"
    )
    print("e abra http://127.0.0.1:8000")
    pessoa = next(s for s in demo.SOLICITANTES if s[2] == "Marketing")
    print(f"\nEntre como: {pessoa[0]} · {pessoa[2]}")
    print("Cole no chat:")
    print(
        f"  Preciso do comprovante do pagamento de {hoje:%d/%m/%Y} da {pag['fornecedor']}, "
        f"no valor de {demo.valor_br(pag['valor'])}."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
