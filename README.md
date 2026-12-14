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

## Chat: pedir o comprovante e receber na hora
Em vez de pedidos espalhados por e-mail e Slack, a pessoa pede no chat e o Ledger decide na hora: envia, pergunta o que falta ou encaminha ao financeiro. O chat chama **a mesma decisão do modo em lote, com a mesma trava final**. Ele não tem regra de política própria.

```bash
uv sync --extra demo                       # ou: .venv/Scripts/python -m pip install -e ".[demo]"
uv run streamlit run scripts/chat.py       # abre em http://localhost:8501, sobre a base em data/processado
```
Com Docker (a imagem não foi testada nesta máquina, ver o aviso abaixo):
```bash
docker run --rm -p 8501:8501 -v "$PWD/data:/app/data" -v "$PWD/saida:/app/saida" agente-comprovantes chat
```

- **Quem é você:** escolha a pessoa na barra lateral. Isso simula o login (SSO) de produção. A identidade vem do login e a área vem sempre do cadastro, nunca do texto nem de assinatura de e-mail (ver `docs/arquitetura.md`).
- **Motor:** a barra lateral oferece três motores:
  - *Regras* não usa IA e funciona sem chave e sem internet. É o padrão sem `ANTHROPIC_API_KEY`.
  - *Local (Ollama)* usa o adaptador existente. Se o Ollama não estiver no ar, aparece um aviso.
  - *Claude* só fica habilitado se houver chave no servidor.
- **Como decidi:** é a visão do financeiro, ligada por um interruptor na barra lateral (desligado por padrão). Embaixo de cada resposta mostra:
  - as ferramentas chamadas, em ordem, com argumentos e resultado;
  - se a trava final agiu;
  - o motor, o tempo e o custo.

  Quem pede não vê essa seção, porque ela mostra o que a busca encontrou, inclusive pagamentos de outras áreas. O interruptor só existe se o servidor for iniciado com `LEDGER_VISAO_FINANCEIRO=1`. Sem a variável, não há interruptor nem "Como decidi", e quem usa o chat não consegue ligá-los.

  Em produção, essa visão viria do perfil no login (SSO), só para o time financeiro; a variável é a versão da demo. Para abrir o chat com a visão ligada na demonstração:
  ```powershell
  $env:LEDGER_VISAO_FINANCEIRO="1"; uv run streamlit run scripts/chat.py
  ```
  ```bash
  LEDGER_VISAO_FINANCEIRO=1 uv run streamlit run scripts/chat.py
  ```
- **Sigilo da resposta:** o texto ao solicitante só depende do pedido e de regras públicas, nunca do que a busca encontrou. Um pagamento de outra área e um pagamento inexistente recebem exatamente o mesmo texto (ver `docs/arquitetura.md`).
- **Conversa:** quando o Ledger pergunta, a resposta da pessoa se junta ao pedido original e ele decide de novo. São no máximo 3 voltas; depois disso, o pedido é escalado.
- **Registros (fora do git):**
  - cada decisão vai para `saida/rastros_chat.jsonl`;
  - cada escalado vai para `saida/fila_humana.csv`, com o motivo e o rastro.
- **Base sempre em dia:** o rodapé mostra "base atualizada em … · pagamentos até …". Se a base mudar com o chat aberto, a próxima pergunta já usa a versão nova.

As telas abaixo usam a **base sintética de demonstração** (pessoas, fornecedores e pagamentos inventados):

| Envio (pagamento que chegou hoje), com a visão do financeiro ligada | Pergunta e resposta | Escalado (outra área): o mesmo texto de um pagamento inexistente |
|---|---|---|
| ![Envio](docs/img/chat_envio.png) | ![Pergunta e resposta](docs/img/chat_pergunta.png) | ![Escalado](docs/img/chat_escalar.png) |

### Demonstração de dado novo (para a banca)
```bash
uv run python scripts/demo_dado_novo.py
```
O script faz, em ordem:
1. monta a base sintética numa pasta temporária (só na primeira vez);
2. grava um arquivo com um pagamento de **hoje**;
3. roda `atualizar_base.py` sobre essa pasta;
4. imprime o comando para abrir o chat nessa base, quem escolher e a frase para colar.

Ele nunca toca em `data/` nem em `saida/`. Rodar de novo com o chat aberto mostra a troca de base sem reiniciar.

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
src/agente_comprovantes/   código do agente (ingestão, normalização, base, ferramentas, política, LLM, chat, demo)
scripts/                   pontos de entrada (inclui chat.py, a tela do chat em Streamlit)
tests/                     testes (pytest)
docs/                      arquitetura, operação, qualidade dos dados, log de uso de IA, custo
Dockerfile                 comandos atualizar | lote | chat (dados por volume, chave por variável)
saida/predicoes.csv        entregável
```

## Decisões de política
Ver a tabela em `CLAUDE.md`; será trazida para cá com a validação nos 200 pedidos de treino.
