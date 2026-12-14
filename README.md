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

O chat tem duas partes:
- **a API** (FastAPI, `src/agente_comprovantes/api.py`): é a porta de entrada do Ledger. A página é um cliente dela; um portal interno ou um bot de Slack chamariam a mesma API;
- **a página** (`src/agente_comprovantes/static/`): HTML, CSS e JavaScript puro, sem build. É servida pela própria API.

```bash
uv sync --extra api                        # ou: .venv/Scripts/python -m pip install -e ".[api]"
uv run python scripts/servidor.py          # abre em http://127.0.0.1:8000, sobre a base em data/processado
# o mesmo, direto pelo uvicorn:
uv run uvicorn agente_comprovantes.api:criar_app_do_ambiente --factory
```
Com Docker (a imagem não foi testada nesta máquina, ver o aviso abaixo):
```bash
docker run --rm -p 8000:8000 -v "$PWD/data:/app/data" -v "$PWD/saida:/app/saida" agente-comprovantes chat
```

**Endpoints**

| Método e caminho | Para quê |
|---|---|
| `GET /health` | saúde (a base abriu?) |
| `GET /api/base` | versão da base, `atualizada_em`, `pagamentos_ate` e o texto do rodapé |
| `GET /api/solicitantes` | quem pode entrar (só na demo do login) |
| `POST /api/entrar` `{email}` / `POST /api/sair` | login da demo (em produção, o SSO) |
| `GET /api/sessao` | quem entrou, se há visão do financeiro e, só nela, os motores disponíveis |
| `POST /api/conversas` | inicia uma conversa |
| `POST /api/conversas/{id}/mensagens` `{texto}` | uma volta: a decisão e o texto da resposta (`motor` só é aceito na visão do financeiro) |

- **Quem é você:** no topo, "Entrar como" simula o login (SSO) de produção. A sessão é um cookie com um identificador aleatório (HttpOnly, SameSite=Strict); quem entrou fica **no servidor**. O corpo da requisição só traz o texto: um campo `email` ou `area` enviado pelo navegador é ignorado. A área vem sempre do cadastro (ver `docs/arquitetura.md`).
- **Motor:** quem pede não vê nem escolhe o motor. Vale o motor do servidor, definido em `LEDGER_MOTOR`:
  - `regras` (padrão) não usa IA e funciona sem chave e sem internet;
  - `ollama` usa o modelo local pelo adaptador existente;
  - `claude` precisa de `ANTHROPIC_API_KEY` no servidor.

  Se o motor configurado estiver indisponível, o Ledger usa o de regras e registra o motivo no log do servidor; a tela não mostra nada técnico. A API ignora o campo `motor` vindo do navegador. Só na visão do financeiro a página mostra o seletor de motor e a linha com os que estão fora do ar, e só então a API aceita a escolha.
- **Cartão do comprovante:** no envio, o balão traz só a saudação e "Segue o comprovante do pagamento a …"; data, valor, final da conta e protocolo ficam no cartão, sem repetir. A API devolve o texto completo da política (o mesmo do `predicoes.csv`); muda só a apresentação na página.
- **Como decidi:** é a visão do financeiro. Embaixo de cada resposta, recolhível, mostra:
  - as ferramentas chamadas, em ordem, com argumentos e resultado;
  - se a trava final agiu;
  - o motor, o tempo e o custo.

  Quem pede não vê essa seção, porque ela mostra o que a busca encontrou, inclusive pagamentos de outras áreas. Ela só existe se o servidor for iniciado com `LEDGER_VISAO_FINANCEIRO=1`. Sem a variável, **a API nem devolve** o "Como decidi" (nem a justificativa interna nem o motor usado), e a página não mostra o interruptor nem o seletor de motor.

  Em produção, essa visão viria do perfil no login (SSO), só para o time financeiro; a variável é a versão da demo. Para abrir o chat com a visão ligada na demonstração:
  ```powershell
  $env:LEDGER_VISAO_FINANCEIRO="1"; uv run python scripts/servidor.py
  ```
  ```bash
  LEDGER_VISAO_FINANCEIRO=1 uv run python scripts/servidor.py
  ```
- **Sigilo da resposta:** o texto ao solicitante só depende do pedido e de regras públicas, nunca do que a busca encontrou. Um pagamento de outra área e um pagamento inexistente recebem exatamente o mesmo texto (ver `docs/arquitetura.md`).
- **Segurança da página:**
  - todo texto (da pessoa e do Ledger) entra na página por `textContent`, nunca como HTML: é a proteção contra XSS (há teste);
  - a CSP só aceita arquivos da própria origem, sem script inline;
  - não há CORS: outro site não consegue chamar a API pelo navegador de quem está logado;
  - o limite de 1.000 caracteres é validado na API, não só na página;
  - a chave de API fica só no servidor;
  - nenhuma conta completa nem código de barras sai da API.
- **Conversa:** quando o Ledger pergunta, a resposta da pessoa se junta ao pedido original e ele decide de novo. São no máximo 3 voltas; depois disso, o pedido é escalado.
- **Registros (fora do git):**
  - cada decisão vai para `saida/rastros_chat.jsonl`;
  - cada escalado vai para `saida/fila_humana.csv`, com o motivo e o rastro.
- **Base sempre em dia:** o rodapé mostra "base atualizada em … · pagamentos até …" e se atualiza sozinho a cada 30 s. Se a base mudar com o servidor no ar, a próxima pergunta já usa a versão nova.

As telas abaixo usam a **base sintética de demonstração** (pessoas, fornecedores e pagamentos inventados):

| Envio, com a visão do financeiro ligada | Pergunta e resposta |
|---|---|
| ![Envio](docs/img/chat_envio.png) | ![Pergunta e resposta](docs/img/chat_pergunta.png) |
| **Escalado (outra área): o mesmo texto de um pagamento inexistente** | **No celular** |
| ![Escalado](docs/img/chat_escalar.png) | ![Celular](docs/img/chat_celular.png) |

### Demonstração de dado novo (para a banca)
```bash
uv run python scripts/demo_dado_novo.py
```
O script faz, em ordem:
1. monta a base sintética numa pasta temporária (só na primeira vez);
2. grava um arquivo com um pagamento de **hoje**;
3. roda `atualizar_base.py` sobre essa pasta;
4. imprime o comando para subir o servidor nessa base, quem escolher e a frase para colar.

Ele nunca toca em `data/` nem em `saida/`. Rodar de novo com o servidor no ar mostra a troca de base sem reiniciar.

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
src/agente_comprovantes/   código do agente (ingestão, normalização, base, ferramentas, política, LLM, chat, API, demo)
  static/                  a página do chat (HTML, CSS e JavaScript puro, servida pela API)
scripts/                   pontos de entrada (inclui servidor.py, que sobe a API e a página)
tests/                     testes (pytest)
docs/                      arquitetura, operação, qualidade dos dados, log de uso de IA, custo
Dockerfile                 comandos atualizar | lote | chat (dados por volume, chave por variável)
saida/predicoes.csv        entregável
```

## Decisões de política
Ver a tabela em `CLAUDE.md`; será trazida para cá com a validação nos 200 pedidos de treino.
