# Ledger — agente de comprovantes

Case Next AI · Grupo OLX.

> README provisório. Será completado ao fim das fases.

O **Ledger** é um agente com ferramentas que, para cada pedido de comprovante de pagamento, decide uma de três ações: `enviar`, `pedir_informacao` ou `escalar`.

**Princípio:** a IA entende e decide; as ferramentas garantem as regras; o humano só recebe o que a política manda escalar. Uma trava final em código bloqueia qualquer `enviar` que não passe na checagem de permissão.

## Onde colocar a base
A base **não** está no repositório. Descompacte `base_candidato.zip` de modo que fique assim:

```
data/base_candidato/
  comprovantes/{xml,txt,excel}/
  pedidos/{pedidos.csv, slack_export.json, emails/*.eml}
  treino/respostas_treino.csv
  centros_de_custo.xlsx
  dicionario_layouts.md
  politica_atendimento.md
```

## Instalação
Requer Python 3.11+ e [uv](https://docs.astral.sh/uv/).

```bash
uv sync
cp .env.example .env   # e preencha a chave e o modelo
```

Sem o `uv`, dá para instalar com o Python direto (foi assim nesta máquina) e depois rodar os comandos abaixo com `.venv/Scripts/python` (Windows) ou `.venv/bin/python` no lugar de `uv run python`:
```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e . pytest ruff   # Linux/macOS: .venv/bin/python
```

## Uso
```bash
uv run python scripts/construir_base.py   # monta a base do zero em data/processado/ (~1,5 min)
uv run python scripts/avaliar.py          # decisor por regras nos 200 de treino
uv run python scripts/rodar_agente.py --modelo claude-haiku-5-5   # gera saida/predicoes.csv
uv run pytest
```

## Chegaram dados novos? Faça assim
1. Copie os arquivos novos para a pasta de entrada (`data/base_candidato/comprovantes/`, ou a pasta em `ENTRADA_PAGAMENTOS`). Não precisa apagar nem renomear os antigos.
2. Atualize a base. Só os arquivos novos ou alterados são lidos:
   ```bash
   uv run python scripts/atualizar_base.py
   ```
   O código de saída é **0** se está tudo certo, **1** se algum arquivo novo foi para a quarentena e **2** se a atualização foi bloqueada (a base anterior continua no ar).
3. Se saiu 1 ou 2, leia o motivo em `data/processado/qualidade_dados.md` (Parte 1 – Invariantes e a lista de arquivos de entrada).
4. Processe os pedidos novos. Os já decididos são pulados; use `--reprocessar-versao-antiga` para refazer os que foram decididos com uma base anterior:
   ```bash
   uv run python scripts/rodar_agente.py --modelo claude-haiku-5-5
   ```
5. Confira os alertas de deriva no fim da execução (`saida/execucoes.jsonl`).

O agente em execução percebe a base nova sozinho, sem reiniciar. Agendamento, Docker e monitoramento estão em `docs/operacao.md`.

> **Docker:** o `Dockerfile` e os comandos `atualizar`, `lote` e `chat` foram escritos, mas a imagem **não foi construída nem testada** nesta máquina (o Docker não está instalado). Trate-os como ponto de partida, não como algo verificado.

## Estrutura
```
src/agente_comprovantes/   código do agente (ingestão, normalização, base, ferramentas, política, LLM)
scripts/                   pontos de entrada
tests/                     testes (pytest)
docs/                      arquitetura, operação, qualidade dos dados, log de uso de IA, custo
Dockerfile                 comandos atualizar | lote | chat (dados por volume, chave por variável)
saida/predicoes.csv        entregável
```

## Decisões de política
Ver a tabela em `CLAUDE.md`; será trazida para cá com a validação nos 200 pedidos de treino.
