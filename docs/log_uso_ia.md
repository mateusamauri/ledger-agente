# Log de uso de IA

Registro de todo trecho relevante feito com ajuda de IA: o que foi pedido, o que saiu certo e o que eu precisei corrigir. Uma entrada por sessão ou por tarefa relevante, da mais antiga para a mais recente.

## Modelo de entrada

```markdown
### AAAA-MM-DD — <título curto>
- **Ferramenta/modelo:** <ex.: Claude Code (Opus)>
- **Objetivo:** <o que eu queria resolver>
- **Prompt resumido:** <o que pedi, em 1 a 3 linhas>
- **Resultado:** <o que a IA entregou; arquivos criados/alterados>
- **O que saiu certo:** <o que aproveitei sem mudar>
- **Correções feitas por mim:** <o que estava errado ou incompleto e como corrigi; "nenhuma" se for o caso>
- **Como validei:** <testes, scripts, conferência manual>
```

---

## Entradas

### 2026-12-13 — Esqueleto do projeto
- **Ferramenta/modelo:** Claude Code (Opus)
- **Objetivo:** criar a estrutura de pastas, configuração e documentação inicial, sem lógica.
- **Prompt resumido:** ler o CLAUDE.md; criar pastas, pyproject.toml, .gitignore, .env.example, README provisório e este log; conferir a base em `data/base_candidato/` sem ler o conteúdo.
- **Resultado:** estrutura `src/agente_comprovantes/` com módulos vazios, `scripts/`, `tests/`, `docs/`, `saida/`; arquivos de configuração. Base conferida: 100 XML, 50 TXT, 25 XLSX, 1 CSV + 1 JSON + 2.000 .eml de pedidos, 1 CSV de treino (bate com o CLAUDE.md).
- **O que saiu certo:** <preencher após revisar>
- **Correções feitas por mim:** <preencher após revisar>
- **Como validei:** <preencher>

### 2026-12-14 — Leitores, padronização e base canônica
- **Ferramenta/modelo:** Claude Code (Opus)
- **Objetivo:** ler as 175 fontes de forma tolerante, padronizar campos, marcar a qualidade, deduplicar por protocolo e conferir os rodapés.
- **Prompt resumido:** implementar `ingestao/` e `normalizacao.py` seguindo os "Fatos da base"; marcar em vez de descartar; corrigir só com evidência; a 2ª via prevalece; gerar `pagamentos.parquet` e `docs/qualidade_dados.md`; testes com casos montados à mão e um teste de integração com as metas.
- **Resultado:** leitores `ingestao/{xml,txt,excel,comum}.py`, `normalizacao.py`, `cadastro.py`, `base.py`, `scripts/construir_base.py`; 75 testes passando e 2 falhas esperadas (xfail) documentadas. Foram lidos 149.997 registros; os pares de vias (500), as duplicatas (902/439), os registros sem protocolo (950), os fornecedores de fora do cadastro (1.265) e a folha (4) batem com o CLAUDE.md.
- **Erros da IA corrigidos na própria sessão (antes da revisão):**
  - os validadores do reparo de linha grudada estavam frouxos (aceitavam nome começando com "," e CNPJ cortado no meio), o que deixava 34 linhas sem reparo; foram apertados com base no cadastro (nenhum nome tem dígito);
  - CNPJ com espaço interno ("/ 0001") quebrava 1 linha;
  - o formatador de milhar do relatório trocava as vírgulas do texto;
  - o teste do layout fixo mostrou que um CC completo era descartado quando só o espaço final tinha sido cortado.
- **Divergências com o CLAUDE.md, levadas ao humano (não ajustadas):** 48/48 rodapés batendo (não 47); 147.206 protocolos únicos (não 147.202); CC vazio = 1.605 (não 2.069, sem explicação confirmada).
  - A IA chegou a afirmar no relatório que "vazios + sem hífen = 2.069"; a conta não fechava depois de outro ajuste, e o texto foi trocado por "em aberto".
- **O que saiu certo:** <preencher após revisar>
- **Correções feitas por mim:** <preencher após revisar>
- **Como validei:** `pytest` (unitários + integração na base real), `ruff check`, conferência das metas no relatório.

### 2026-12-14 — Leitura e extração dos pedidos
- **Ferramenta/modelo:** Claude Code (Opus)
- **Objetivo:** ler CSV, Slack e e-mail num formato único e extrair por regras o fornecedor, a data, o mês, os valores, a forma, a folha e a referência relativa.
- **Prompt resumido:** implementar `pedidos.py` com a área sempre vinda do cadastro; cobrir "do fornecedor X", datas ISO e "7 de maio", folha com mês de referência, valor aproximado separado do exato e "ontem" sem converter em data; medir a cobertura e listar os não lidos.
- **Resultado:** `pedidos.py`, `scripts/extrair_pedidos.py` (gera `data/processado/pedidos.parquet` e `docs/extracao_pedidos.md`), `tests/test_pedidos.py` e `tests/test_integracao_pedidos.py`. As regras leem os 8.000 pedidos sem sobra de número, mês ou nome. Conferido contra o gabarito: nos 100 pedidos `enviar` do treino, nome, data, mês, valores e forma batem 100% com o pagamento apontado.
- **Achado levado ao humano:** a heurística "a primeira palavra do nome existe no cadastro" não separa os erros de digitação dos inexistentes, porque todos os 445 nomes com erro de digitação erram justamente na primeira palavra. A semelhança da primeira palavra separa: erros de digitação ≥ 89 e inexistentes ≤ 75.
  - **CORREÇÃO (conferência humana, sessão seguinte):** o "≤ 75" estava **errado**. A IA olhou só uma amostra de 30 nomes e não calculou o máximo. Com `fuzz.ratio` na primeira palavra, "Marujo" fica com 83,3 contra "Araujo" (15 pedidos). A margem real é de 83,3 (inexistente mais alto) a 88,9 (erro de digitação mais baixo). Remedido e confirmado pela IA na sessão seguinte.
- **Erro da IA corrigido na sessão:** um caso de teste "fora dos modelos" foi lido pelas regras ("do Zé" virou fornecedor); o teste foi trocado.
- **O que saiu certo:** <preencher após revisar>
- **Correções feitas por mim:** <preencher após revisar>
- **Como validei:** `pytest`; conferência contra os 100 `enviar` do treino (script ad hoc, não versionado).

### 2026-12-14 — Ferramentas, política, avaliação e conjunto de robustez
- **Ferramenta/modelo:** Claude Code (Opus)
- **Objetivo:** criar as 4 ferramentas determinísticas, a política em código com a trava final, o rascunho de resposta com validador e a avaliação do decisor por regras.
- **Prompt resumido:** `identificar_fornecedor` (nome exato → nome curto de especial → erro de digitação com duas faixas de corte), `buscar_pagamentos` (tolerância do valor aproximado pela precisão do texto; folha pelo mês), `consultar_solicitante`, `checar_permissao`; `politica.py` com a tabela do CLAUDE.md e a trava; `avaliar.py`; 60 pedidos reescritos.
- **Correção do número da sessão anterior:** remedida a distribuição nos 811 nomes que não batem exato. Ela confirma a conferência humana: o erro de digitação mais baixo dá 88,9 e o inexistente mais alto dá 83,3 (Marujo ~ Araujo). Cortes adotados na primeira palavra: ≥ 88 com o nome inteiro ≥ 90 → alta; de 80 a 88 → baixa (escala); < 80 → nenhum. Resultado nos 8.000: 6.689 exatos, 79 nomes curtos, 432 erros de digitação com alta, 15 Marujo com baixa e 285 nenhum.
- **Resultado:** treino original 200/200, sem nenhum envio indevido; protocolo e arquivo batem nos 100 `enviar`. Nenhuma decisão da tabela discordou do gabarito. Valor aproximado com ±R$ 50 → 1 candidato nos 500 pedidos.
- **Conjunto de robustez:** `tests/dados/pedidos_reescritos.csv`, com **60 textos escritos pela IA** a partir de pedidos do treino (estratificados por motivo do gabarito), mantendo o gabarito do original. Antes de usar "e pouco", "semana do dia 10" e valores aproximados por extenso, a IA conferiu nos pagamentos reais que a informação continuava verdadeira e o pagamento continuava único. **Conferidos por mim:** <preencher>. O decisor por regras acerta 32/60 (53,3%), sem nenhum envio indevido. É a linha de base que o agente com IA precisa superar.
- **O que saiu certo:** <preencher após revisar>
- **Correções feitas por mim:** <preencher após revisar>
- **Como validei:** `pytest` (120 passando, 2 xfail já conhecidos), `scripts/avaliar.py` e `scripts/avaliar.py --reescritos`.

### 2026-12-14 — Agente com IA (adaptadores, laço, rastros, avaliação)
- **Ferramenta/modelo:** Claude Code (Opus)
- **Objetivo:** criar o agente com tool use nativo (`llm/anthropic.py`, `llm/ollama.py`, `agente.py`), com a trava final de `politica.py`, rastros por pedido, cache de prompt, avaliação contra as regras e execução retomável dos 7.800.
- **Prompt resumido:** o modelo recebe o texto original, o nome do solicitante e as ferramentas (incluindo `extrair_campos`) e encerra com `registrar_decisao`; o prompt de sistema traz a política e a ordem de checagem; o modelo não decide permissão; `temperature=0`, limite de 8 turnos e novas tentativas; falha vira escalar com "falha do agente", nunca as regras em silêncio; rastros em `saida/rastros.jsonl`; avaliar nos 200 + 60 contra as regras (e Sonnet, se der); parar antes dos 7.800.
- **Conferido na documentação oficial (14/12/2026):**
  - os modelos são `claude-haiku-5-5` (US$ 0,10 / 0,50 por milhão de tokens; leitura de cache US$ 0,01) e `claude-sonnet-5-5` (US$ 2 / 10; leitura de cache US$ 0,10);
  - o SDK instalado (anthropic 2.20.0) envia a versão de API `2026-10-21`, que **recusa `temperature`** em todos os modelos, por isso o pedido de `temperature=0` não é atendível no Claude. A variação fica contida pelo esquema estrito das ferramentas (ação como enum) e pela trava; no Ollama, `temperature=0` é usado;
  - `tool_choice` forçado não é usado (`auto` + instrução no prompt);
  - o cache mínimo é de 512 tokens, e o prefixo fixo (ferramentas + sistema) passa disso.
- **Decisões de desenho tomadas pela IA (para revisão):**
  - `consultar_solicitante` e `checar_permissao` não recebem a área do modelo: a área vem sempre do cadastro do pedido em atendimento;
  - `checar_permissao` e `registrar_decisao(enviar)` só aceitam pagamentos que a busca devolveu naquele pedido; o protocolo e o arquivo enviados vêm da base, nunca do texto do modelo;
  - o modelo nunca vê a conta completa nem o código de barras, só `conta_final` (4 dígitos) e `boleto`;
  - em pedir/escalar, uma resposta que cite protocolo ou viole o validador é trocada pelo texto padrão (a ação não muda) e o rastro marca `resposta_substituida`;
  - foi acrescentado o filtro de período (`data_inicio`/`data_fim`) em `buscar_pagamentos`, para "semana do dia 10" ser filtrado por código e não por palpite do modelo;
  - a falta de credencial interrompe a execução em vez de escalar todos os pedidos.
- **Resultado:** código e 24 testes novos, com modelo falso e SDK simulado (sem rede). Eles cobrem a trava final valendo para a IA, o limite de turnos, a falha da API, um modelo que não registra a decisão, argumentos inválidos, o formato da requisição (sem temperature, cache no sistema, strict) e a retomada da execução.
- **Pendente:** a avaliação real nos 260 não rodou porque falta a chave da API nesta máquina (não há `.env`). O Ollama também não está instalado, então `llm/ollama.py` não foi testado contra um servidor real.
- **O que saiu certo:** <preencher após revisar>
- **Correções feitas por mim:** <preencher após revisar>
- **Como validei:** `pytest`, `ruff check`; ensaio de `scripts/avaliar.py --agente` até a chamada à API (parou na credencial, como esperado).

### 2026-12-14 — Base incremental, quarentena, invariantes, versão, deriva e atualização automática
- **Ferramenta/modelo:** Claude Code (Opus)
- **Objetivo:** permitir que a base receba arquivos aos poucos com o mesmo resultado da montagem completa, sem servidor, banco externo, agendador nem monitor de pasta (só Python, Parquet e DuckDB).
- **Prompt resumido:**
  - manifesto por arquivo e cache por sha256;
  - quarentena;
  - invariantes que bloqueiam a publicação, com troca atômica;
  - `conflito_entre_copias`;
  - `versao.json` com `versao_base`, `atualizada_em` e `pagamentos_ate`;
  - deriva em `execucoes.jsonl`;
  - retomada por versão;
  - aviso de "pode ainda não ter chegado";
  - troca da base sem reiniciar;
  - Docker;
  - `docs/operacao.md`;
  - testes sintéticos.
- **Resultado:**
  - código: `atualizacao.py` e `relatorio.py` (novos), `scripts/atualizar_base.py` (novo; `construir_base.py` virou `--do-zero`), mais mudanças em `base.py`, `ferramentas.py`, `politica.py`, `agente.py`, `resposta.py` e `rodar_agente.py`;
  - entrega: `Dockerfile` com `docker/entrypoint.sh`, `docs/operacao.md`, `docs/arquitetura.md` e a seção do README;
  - os METAS fixos saíram do código e o retrato desta base foi para `tests/test_integracao.py`; os 2 xfail antigos viraram asserções (48/48 rodapés, 147.206 protocolos únicos).
- **Conferências:**
  - `pagamentos.parquet` e `registros.parquet` antes e depois: **diferença zero** (mesmo esquema, mesma tabela, 148.156 e 149.997 linhas);
  - montagem completa: 87 s; reconstrução a partir do cache: 62 s; atualização sem mudança: 0,7 s (cerca de 2 s com a partida do Python);
  - decisor por regras: 200/200 no treino e 32/60 nos reescritos, como antes.
- **Achado sobre a deduplicação ("verifique o que a dedup faz hoje"):** antes, qualquer cópia com campo diferente recebia `copias_divergentes`, **inclusive a 1ª via contra a 2ª**. Era um falso conflito possível, porque a 2ª via pode legitimamente corrigir a 1ª. Agora só cópias da mesma via que discordam viram `conflito_entre_copias`; a diferença entre vias vira observação ("vale a 2ª via"). Nesta base nenhum caso cai em conflito, por isso a saída não mudou.
- **Decisões tomadas pela IA (para revisão):**
  - a quarentena também recebe o arquivo que tem registros mas **nenhum protocolo válido** (texto qualquer lido como linhas);
  - em arquivo idêntico com outro nome, o canônico é o primeiro na ordem dos caminhos;
  - a chave do cache inclui um hash do código dos leitores, e a decisão de "sem mudança" inclui um hash do código da base, para que uma correção no código nunca reaproveite resultado velho;
  - a folga do aviso de atraso é de 3 dias antes de `pagamentos_ate`;
  - `consultar_solicitante` passou a buscar a área no cadastro **atual**, para a permissão seguir o cadastro novo sem reiniciar;
  - outra atualização em curso devolve o código 1 (alerta), não o 2;
  - o comando `chat` do Docker ainda só avisa que não está implementado.
- **Erros da IA corrigidos na sessão:**
  - um arquivo antes marcado como duplicado podia reaproveitar o veredito velho ao virar canônico (foi achado na revisão do próprio código e corrigido);
  - rodar o script a partir dos testes sobrescreveria `docs/qualidade_dados.md`; agora só a pasta de saída padrão copia o relatório para `docs/`;
  - um teste supunha que o arquivo original seria o canônico, mas "lote (cópia).txt" vem antes de "lote.txt" na ordenação; o teste foi corrigido, não o código.
- **Não testado:** a imagem Docker não foi construída (Docker não está instalado nesta máquina).
- **O que saiu certo:** <preencher após revisar>
- **Correções feitas por mim:** <preencher após revisar>
- **Como validei:** `pytest` completo, com a base real (177 passando, nenhum xfail), `ruff check`, comparação dos parquets com a cópia de antes da fase, `scripts/avaliar.py` e `--reescritos`.

### 2026-12-14 — Ambiente após a renomeação, nome Ledger e repositório git
- **Ferramenta/modelo:** Claude Code (Opus)
- **Objetivo:** conferir o ambiente depois que a pasta mudou de `AgenteFinanceiro` para `LedgerAgenteFinanceiro`, aplicar os ajustes que faltavam e criar o repositório git com commits por área.
- **Resultado:**
  - **Ambiente:** o `.venv` tinha quebrado. `python -m pytest` ainda funcionava, mas `pytest.exe` e `ruff.exe` apontavam para a pasta antiga. O `uv` não está instalado nesta máquina, então o `.venv` foi recriado com `python -m venv` + `pip install -e . pytest ruff`. O README ganhou uma nota com essa alternativa.
  - **Ajustes conferidos antes de mexer:** já estavam aplicados o `.gitignore` com `saida/divergencias.csv` e `saida/fila_humana.csv`, o aviso de atraso comparando (ano, mês) com o teste da virada de ano, e o aviso de Docker não testado no README e em `docs/operacao.md`. Não foram refeitos.
  - **Nome Ledger:** entrou no título do README ("Ledger — agente de comprovantes"), em `docs/arquitetura.md` e em `docs/operacao.md`. O pacote `agente_comprovantes` e as pastas não mudaram.
  - **Git:** repositório próprio na pasta do projeto (branch `main`). Antes disso, a pasta só aparecia dentro de um repositório da pasta do usuário. A lista de arquivos foi conferida e aprovada antes do primeiro commit: nada de `data/`, `.env`, `.venv`, `.parquet`, rastros, divergências, fila humana nem `saida/avaliacao`, e nenhuma chave no conteúdo (os e-mails dos testes são fictícios). Foram 4 commits, um por área: base de dados; ferramentas e política; agente; operação e documentação.
- **Decisões tomadas por mim:** `tests/dados/pedidos_reescritos.csv` (60 pedidos reescritos, derivados da base) entra no git porque os testes dependem dele. `.gitignore` e `pyproject.toml` vão no primeiro commit.
- **Não feito:** `ruff format --check` acusa 19 arquivos fora do formato. O projeto só exige `ruff check`, então nada foi reformatado.
- **Como validei:** `pytest` completo com a base real (181 passando), `ruff check` limpo, `git add --dry-run` revisado antes do commit.

### 2026-12-14 — Chat do Ledger (modo conversa) e demonstração de dado novo
- **Ferramenta/modelo:** Claude Code (Opus)
- **Objetivo:** um chat onde a pessoa pede o comprovante e o Ledger resolve na hora, usando o mesmo núcleo de decisão do lote.
- **Prompt resumido:**
  - Streamlit ou FastAPI (escolher e justificar);
  - identidade pelo login, simulado por uma lista do cadastro;
  - motores na barra lateral (regras, Ollama, Claude);
  - "Como decidi" a partir do rastro;
  - voltas de pergunta e resposta, com limite de 3;
  - cartão de envio e fila humana;
  - rodapé com a versão da base;
  - segurança da tela;
  - `scripts/demo_dado_novo.py`, rastros fora do git, README com capturas.
- **Escolha:** Streamlit. Os componentes de chat já existem, tudo fica em Python e o código roda no servidor, então a chave não vai ao navegador. Ele já estava previsto no `pyproject.toml` (extra `demo`).
- **Resultado:**
  - `chat.py`: o núcleo da conversa, sem interface;
  - `demo.py`: a base sintética;
  - `scripts/chat.py`: a tela;
  - `scripts/demo_dado_novo.py`, `.streamlit/config.toml` e o comando `chat` no Docker;
  - 17 testes em `tests/test_chat.py`, sem chave e sem rede. Eles cobrem as três ações, o modelo falso perguntando e decidindo de novo com o pedido original, o limite de 3 voltas, a trava agindo no chat, a área vinda do cadastro e não do texto, a troca de base com o chat aberto e a tela via `streamlit.testing`.
- **Decisões tomadas pela IA (para revisão):**
  - **Limite de voltas:** são "3 voltas" = 3 decisões por pedido. Se a 3ª ainda for `pedir_informacao`, vira `escalar`. A pessoa responde no máximo 2 vezes.
  - **Resposta da pessoa:** entra como "Complemento: …" depois do pedido original, e o pedido inteiro é decidido de novo, sem memória escondida.
  - **Rastro do motor de regras:** um gravador embrulha as ferramentas e anota as chamadas no formato do rastro do agente. Ele só observa e não muda nenhuma regra.
  - **Base sintética** (pessoas e fornecedores inventados, `@demo.example`), em vez de uma cópia da base real, no `demo_dado_novo.py` e nas capturas de tela. Ela atualiza em menos de 1 s (a base real levaria cerca de 1 min) e não mostra dado de ninguém. O script recusa as pastas `data/` e `saida/`.
  - **Máscara da tela:** troca sequências de 20 ou mais dígitos (o mesmo corte do validador de código de barras). CNPJ e protocolo continuam visíveis.
  - **Motor padrão:** Claude se houver chave; senão, regras.
- **Erros da IA corrigidos na sessão:**
  - a ordem das mensagens do `demo_dado_novo.py` saía trocada (faltava `flush` antes do subprocesso);
  - o ícone do escalar ficava quase invisível;
  - o botão "Deploy" do Streamlit aparecia (desligado no `config.toml`).
- **Achado:** o `versao.json` da base real ainda aponta o cadastro para a pasta antiga `AgenteFinanceiro`. Não quebra nada, porque o código cai no cadastro já carregado, e some na próxima execução do `atualizar_base.py`.
- **Não testado:**
  - o motor Ollama de verdade (o Ollama não está instalado; a tela mostra o aviso);
  - o motor Claude de verdade (não há chave nesta máquina);
  - a imagem Docker.
- **O que saiu certo:** <preencher após revisar>
- **Correções feitas por mim:** <preencher após revisar>
- **Como validei:**
  - `pytest` completo (198 passando) e `ruff check`;
  - o chat rodando no navegador (Edge via Playwright, numa pasta temporária fora do projeto) nas 3 conversas das capturas;
  - a troca de base ao vivo: página aberta, `demo_dado_novo.py` rodado por fora, e a pergunta seguinte achou o pagamento novo sem reiniciar.

### 2026-12-14 — Sigilo da resposta: o texto ao solicitante não pode depender da busca
- **Ferramenta/modelo:** Claude Code (Opus)
- **Origem:** a falha foi **apontada na revisão**, não pela IA.
  - A proposta inicial era explicar o motivo do escalar ("esse pagamento é de um centro de custo de outra área").
  - A IA conferiu a política e notou que esse texto confirmaria a existência do pagamento a quem não pode vê-lo.
  - Na revisão, a regra ficou mais rigorosa: o texto só pode depender do pedido e de regras públicas, porque a **diferença** entre duas respostas já revela se o pagamento existe.
  - Antes desta sessão, isso já vazava: o texto de pedir dizia "Encontramos N pagamentos", contando os de outras áreas, e o aviso de atraso só aparecia quando a busca voltava vazia.
- **Prompt resumido:**
  - lista fechada de motivos decididos antes da busca;
  - texto único para tudo que depende da busca;
  - aviso de atraso só pela data;
  - pedir sem contagem;
  - validador e prompt com os mesmos limites;
  - teste de indistinguibilidade;
  - 200/200 sem mudar ação.
- **Resultado:**
  - `politica.resposta_de_escalar` passa a gerar o texto de **todo** escalar: regras, IA, trava, falha e o limite de voltas do chat;
  - `motivo_publico` e `aviso_do_pedido` ficam só com pedido, cadastro e `pagamentos_ate`;
  - `identificar_fornecedor(so_cadastro=True)`;
  - em `resposta.py`: `MOTIVOS_PUBLICOS`, o texto `CONFERENCIA` e `validar_sem_detalhes`;
  - no agente, o texto de escalar do modelo é sempre descartado (fica no rastro);
  - o prompt do agente foi ajustado;
  - 17 testes novos (198 → 215).
- **Escolha no item 4 (pedir_informacao):** não informar a quantidade. Contar só os permitidos ficaria incoerente quando há 1 permitido e outros de outra área: o texto diria "1 pagamento" e ainda perguntaria qual.
- **Conferências:**
  - decisor por regras nos 8.000 pedidos, antes e depois: **zero** diferenças de ação, protocolo e arquivo;
  - `avaliar.py`: 200/200, com zero envios indevidos;
  - nenhum texto de pedir ou escalar viola o validador;
  - os escalados caem em 5 textos (sem a saudação): conferência 1.367; fornecedor 285; folha 200; "ontem" 100; conferência com aviso de atraso 48.
- **Achados e correções durante a sessão (pela IA):**
  - **"Como decidi" para quem pede.** No chat da fase anterior, a seção aparecia para quem pede e mostrava os pagamentos achados, inclusive de outra área, o que anulava a regra. Erro da própria IA; foi visto nas capturas de tela. Virou visão do financeiro, desligada por padrão, com teste.
  - **Fornecedor com pagamentos.** Se o motivo "fornecedor" usasse também os nomes vindos dos pagamentos, um fornecedor fora do cadastro com pagamentos teria texto diferente de um inventado. A consulta passou a ser só no cadastro, com teste.
  - **Zona cinzenta.** Um nome como "Litoral" contra "Litoral Comunicação S.A." caía no motivo "fornecedor" mesmo quando o agente tinha achado o fornecedor, e o texto seria falso. O motivo agora só vale quando o cadastro não tem nada parecido.
  - **Aviso de atraso.** O aviso aparecia junto de motivos sem relação, como "folha só para RH e Finanças" seguido de "pode ainda não ter chegado", em 349 pedidos. Agora ele só acompanha o texto único e o motivo "ontem".
- **Ajuste pedido na revisão final:** o interruptor da visão do financeiro não pode estar ao alcance de quem usa o chat.
  - Agora ele só existe se o servidor for iniciado com `LEDGER_VISAO_FINANCEIRO=1`; em produção, a visão viria do perfil no SSO.
  - Teste: sem a variável, a tela não tem o interruptor nem o "Como decidi" (216 testes passando).
- **Limite que continua (decisão de política, não alterada):** a ação ainda pode revelar algo. Com 1 pagamento da área e 1 de outra, o resultado é `pedir_informacao`; só com o da área, seria `enviar`. Isso vem da regra 3.
- **O que saiu certo:** <preencher após revisar>
- **Correções feitas por mim:** <preencher após revisar>
- **Como validei:**
  - `pytest` completo e `ruff check`;
  - comparação das decisões nos 8.000 pedidos antes e depois;
  - `scripts/avaliar.py`;
  - o chat no navegador (capturas refeitas).

### 2026-12-14 — API (FastAPI) e página própria no lugar do Streamlit
- **Ferramenta/modelo:** Claude Code (Opus)
- **Objetivo:** trocar só a "casca" do chat. A API vira a porta de entrada do Ledger, e a página é um dos clientes; um portal interno ou o Slack chamariam a mesma API. O núcleo (`chat.py`), a decisão, a trava e o sigilo não mudam.
- **Prompt resumido:**
  - API FastAPI em `api.py`, sem regra de política; endpoints de solicitantes, conversa, mensagem, status da base e `/health`;
  - identidade na sessão do servidor, área nunca vinda do navegador; "Como decidi" só com `LEDGER_VISAO_FINANCEIRO=1`, e sem ela a API nem o devolve;
  - página em HTML, CSS e JavaScript puro, sem build, servida pela API;
  - segurança: `textContent` em vez de HTML, sem CORS, limite de 1.000 caracteres na API, chave só no servidor;
  - visual inspirado no Grupo OLX (roxo principal, laranja só para destaque), sem logo, nome ou marca da OLX; responsivo;
  - testes com TestClient; remover o Streamlit só depois de a nova interface passar em tudo;
  - Docker, README, arquitetura, capturas e log; parar antes do commit.
- **Resultado:**
  - `src/agente_comprovantes/api.py`: `criar_app(...)` (configurável nos testes) e `criar_app_do_ambiente()` (variáveis e `.env`);
  - `src/agente_comprovantes/static/`: `index.html`, `estilo.css`, `app.js` e `icone.svg` (um recibo com um visto, desenhado para o Ledger);
  - `scripts/servidor.py` (`python scripts/servidor.py`, porta 8000) ou `uvicorn agente_comprovantes.api:criar_app_do_ambiente --factory`;
  - 22 testes em `tests/test_api.py`;
  - removidos `scripts/chat.py`, `.streamlit/`, o extra `demo` (streamlit) e os 3 testes de tela; o extra novo é `api` (fastapi, uvicorn), e o `httpx` entrou no grupo `dev`;
  - Docker: instala `.[api]`, expõe a porta 8000, e o comando `chat` sobe o `servidor.py`;
  - 4 capturas novas com a base de demonstração (envio com a visão do financeiro, pergunta e resposta, escalado, celular).
- **Decisões tomadas pela IA (para revisão):**
  - **Página dentro do pacote** (`src/agente_comprovantes/static/`, não `static/` na raiz). Assim ela vai junto quando o pacote é instalado sem modo editável, como no Docker (conferido montando o wheel).
  - **Sessão no servidor, sem biblioteca nova:** o cookie leva só um identificador aleatório (`secrets.token_urlsafe`), HttpOnly e SameSite=Strict. Quem entrou e as conversas ficam num dicionário em memória, com limites (500 sessões, 20 conversas por sessão). Trocar de pessoa descarta a sessão anterior. Uma conversa de outra sessão responde 404, igual a uma inexistente.
  - **Corpo da mensagem:** só `texto` e `motor`; campos a mais são ignorados (e não recusados), para o teste mostrar que `area: "Tech"` no corpo não muda nada.
  - **Sem a visão do financeiro, a API também não devolve** a justificativa interna nem o arquivo de origem: os dois falam do que a busca achou. O cartão vai sem o arquivo.
  - **Cabeçalhos de segurança além do pedido:** CSP só com a própria origem e sem script inline, `nosniff`, `no-referrer`, `frame-ancestors 'none'`. `/docs` e `/openapi.json` desligados.
  - **`/api/base`** devolve só versão e datas; o caminho do cadastro no servidor (que está no `versao.json`) não sai.
  - **Login da demo:** `POST /api/entrar` com um e-mail da lista do cadastro; a página entra com a primeira pessoa ao abrir, como fazia a tela anterior.
  - **Interruptor do "Como decidi"** mantido na página (começa desligado), mesmo com a API já filtrando pelo servidor.
- **Erros da IA corrigidos na sessão:**
  - nas capturas sem a variável aparecia a caixa "Como decidi (visão do financeiro)". A API não mandava o "Como decidi", então nada vazava, mas o `display:flex` do CSS vencia o atributo `hidden`. Corrigido com `[hidden] { display: none !important; }` e um teste que confere a regra;
  - a caixa de texto ficava com altura de duas linhas depois do envio (a altura era medida antes de trocar o texto de exemplo);
  - o `entrypoint.sh` ficou com CRLF na pasta de trabalho depois da edição; o git normalizaria no commit, mas o `docker build` copia da pasta. Convertido para LF.
- **Incidente no ambiente:** ao desinstalar o streamlit do `.venv`, o `pip` falhou no meio, porque havia um `streamlit run scripts/chat.py` aberto desde as 17:33 (não iniciado pela IA, que não o encerrou). O pacote foi reinstalado na mesma versão (1.68.0) e os restos do pip foram apagados; `pip check` ficou limpo. O streamlit continua instalado no `.venv`, mas o projeto não depende mais dele: a suíte passa com o import do streamlit bloqueado.
- **Conferência que a CSP fez sozinha:** o Playwright não conseguiu usar `wait_for_function` na página, porque a CSP bloqueia avaliar texto como JavaScript. As capturas passaram a esperar por seletores.
- **Não testado:**
  - Ollama e Claude de verdade (sem Ollama e sem chave nesta máquina; a página mostra o aviso e oferece só o motor de regras);
  - a imagem Docker;
  - o estado de carregando aparece por poucos milissegundos com o motor de regras e não entrou nas capturas.
- **O que saiu certo:** <preencher após revisar>
- **Correções feitas por mim:** <preencher após revisar>
- **Ajustes pedidos na revisão (antes do commit):**
  - **Motor fora do alcance de quem pede.** O seletor de motor e a linha de motores indisponíveis só aparecem com `LEDGER_VISAO_FINANCEIRO=1`. Sem ela, vale o motor do servidor (`LEDGER_MOTOR`, padrão `regras`); se ele estiver indisponível, cai para regras e o motivo vai só para o log do servidor (`ledger.api`). A API ignora o campo `motor` do navegador e não devolve mais o motor usado fora do "Como decidi". 6 testes: o campo ignorado, o motor do servidor valendo, a queda para regras com aviso só no log, `LEDGER_MOTOR` lido do ambiente e, com a visão, a escolha aceita e o motor indisponível recusado.
  - **Balão do envio sem repetição.** Com cartão, a página mostra só a saudação e "Segue o comprovante do pagamento a <fornecedor>"; data, valor, conta e protocolo ficam no cartão. `resposta.py` não mudou: a API continua devolvendo o texto completo (há teste), o mesmo do `predicoes.csv`.
  - Decisão da IA: se o cliente do motor do servidor não inicia (pacote ausente, por exemplo), também cai para regras com aviso no log; só quando o financeiro escolheu o motor a API responde o erro.
- **Como validei:**
  - `pytest` completo: 238 passando com as duas interfaces juntas; 235 depois de remover os 3 testes da tela do Streamlit, rodando com o import do streamlit bloqueado; 241 depois dos ajustes da revisão;
  - `ruff check` limpo;
  - o servidor no ar em duas portas (com e sem `LEDGER_VISAO_FINANCEIRO`), dirigido no Edge via Playwright nas 4 capturas, sem erro no console;
  - o wheel montado contém `static/`.

### 2026-12-14 — Avaliação do agente com claude-haiku-5-5 (200 de treino + 60 reescritos)
- **Ferramenta/modelo:** Claude Code (Opus) rodando `scripts/avaliar.py --agente claude-haiku-5-5 --paralelo 3`
- **Pedido:** ensaio de 10 pedidos para conferir a chave e o custo (parar se passasse de US$ 0,01 por pedido), depois os 260; comparação com as regras; lista de erros e discordâncias. Sem Sonnet e sem os 7.800.
- **Ensaio (10):** 10/10, US$ 0,0011 por pedido no treino e US$ 0,0010 nos reescritos; seguiu para os 260.
- **Resultado (260):**

  | conjunto | decisor | acerto | enviar | pedir | escalar | envios indevidos | travas | falhas | US$/pedido | s/pedido |
  |---|---|---|---|---|---|---|---|---|---|---|
  | treino | regras | 200/200 | 100/100 | 50/50 | 50/50 | 0 | 0 | 0 | 0 | 0,02 |
  | treino | Haiku | 186/200 | 86/100 | 50/50 | 50/50 | 0 | 11 | 0 | 0,00092 | 5,5 |
  | reescritos | regras | 32/60 | – | – | – | 0 | 0 | 0 | 0 | 0,01 |
  | reescritos | Haiku | 51/60 | 22/30 | 14/15 | 15/15 | 0 | 5 | 0 | 0,00090 | 5,5 |

  Custo total US$ 0,24 (cache economizou 62% no treino e 61% nos reescritos); nenhum erro 429. Em todos os `enviar` certos, protocolo e arquivo batem.
- **Achados (corrigidos na entrada seguinte, depois de aprovados):**
  - **Campo `no_cadastro` ambíguo.** A ferramenta devolve `no_cadastro: true` querendo dizer "está no cadastro"; em 6 pedidos o Haiku leu como "não cadastrado" e escalou sem buscar (PED-3368, PED-5481, PED-6631 no treino; PED-0590, PED-0592, PED-0882 nos reescritos). Falha do nome do campo, não do modelo.
  - **Texto de envio com 6 linhas.** Em 16 pedidos o Haiku escolheu o pagamento certo, mas escreveu a resposta com 6 linhas; a trava final barrou e virou escalar. Seguro, mas custa acerto.
  - **Fornecedor na zona cinzenta.** PED-0602 ("Panpa Engenharia ME"): confiança baixa, o Haiku escalou (as regras também).
- **Ganho do Haiku sobre as regras:** nos reescritos, acertou 19 dos 28 pedidos que as regras erravam (fornecedor não lido pelo extrator, valor por extenso, nome com erro de digitação).
- **O que saiu certo:** <preencher após revisar>
- **Correções feitas por mim:** <preencher após revisar>

### 2026-12-14 — Correção dos dois achados da avaliação e nova rodada com o Haiku
- **Ferramenta/modelo:** Claude Code (Opus); avaliação com claude-haiku-5-5
- **Pedido (aprovado na revisão):** texto de envio montado pelo código; renomear `no_cadastro`; testes de regressão; avaliar de novo os 260; sem os 7.800.
- **Achado 1: ferramenta mal nomeada para um agente.** `consultar_solicitante` e os candidatos de `identificar_fornecedor` respondiam `"no_cadastro": true` querendo dizer "está **no** cadastro". Para o modelo, `no_` lê como negação ("not in"), e em 6 dos 260 pedidos o Haiku concluiu que a pessoa não estava cadastrada e escalou sem buscar. O código estava certo e o modelo seguiu a regra: o erro era de **interface**. A resposta de uma ferramenta é o texto que o agente lê, então o nome do campo precisa ser inequívoco em qualquer leitura. Virou `"cadastrado": true/false` nas respostas das ferramentas (agente, `ferramentas.py` e o gravador do chat), e o prompt diz o que cada valor significa. O campo interno `solicitante_no_cadastro` de `pedidos.py` ficou como está: o modelo nunca o vê.
- **Achado 2: o texto de envio era do modelo.** Em 16 pedidos o Haiku escolheu o pagamento certo, mas escreveu a resposta com 6 linhas; a trava final barrava o envio por formato, e o pedido virava escalar. O texto de envio passou a ser sempre `rascunho_enviar`, montado a partir do pagamento devolvido pela busca, como já era o de escalar. O texto do modelo fica só no rastro (`decisao_do_modelo`), com `resposta_substituida`. A trava continua conferindo permissão, confiabilidade, protocolo e o formato do texto final. O prompt agora diz que o texto de envio é do código.
- **Testes (241 → 246):**
  - o texto do modelo com 6 linhas (o texto real do PED-0590), com a conta inteira ou vazio vira o `rascunho_enviar` e o envio segue;
  - a trava continua barrando outra área e protocolo inventado;
  - `consultar_solicitante` devolve `cadastrado` (`true` e `false`), e `no_cadastro` não aparece no prompt, nas ferramentas nem no rastro;
  - o caso antigo "resposta com a conta inteira → trava" deixou de ser bloqueio e virou substituição.
- **Nova avaliação (260):**

  | conjunto | decisor | acerto | enviar | pedir | escalar | envios indevidos | travas | falhas | US$/pedido | s/pedido |
  |---|---|---|---|---|---|---|---|---|---|---|
  | treino | regras | 200/200 | 100/100 | 50/50 | 50/50 | 0 | 0 | 0 | 0 | 0,01 |
  | treino | Haiku | **200/200** (antes 186) | 100/100 | 50/50 | 50/50 | 0 | 0 (antes 11) | 0 | 0,00090 | 4,8 |
  | reescritos | regras | 32/60 | – | – | – | 0 | 0 | 0 | 0 | 0,02 |
  | reescritos | Haiku | **59/60** (antes 51) | 29/30 | 15/15 | 15/15 | 0 | 0 (antes 5) | 0 | 0,00090 | 4,9 |

  Protocolo e arquivo batem em todos os `enviar` certos (100/100 e 29/29). Custo US$ 0,235 nos 260 (cache: 62% e 61% de economia); nenhum erro 429.
- **Erro restante:** PED-0602 ("Panpa Engenharia ME"): `identificar_fornecedor` deu confiança baixa (Pampa Engenharia ME e Pampa Engenharia Ltda quase empatados), e o Haiku escalou, como manda a regra. As regras também erram. Não mexemos nos cortes de semelhança.
- **Discordâncias regras × Haiku:** 0 no treino; 27 nos reescritos, todas com o Haiku certo e as regras erradas (o extrator por regras não lê fornecedor ou valor fora do padrão).
- **O que saiu certo:** <preencher após revisar>
- **Correções feitas por mim:** <preencher após revisar>
- **Como validei:** `pytest` (246) e `ruff check`; `scripts/avaliar.py --agente claude-haiku-5-5 --paralelo 3`; cruzamento dos rastros com as regras e o gabarito.

### 2026-12-15 — Lote dos 7.800 pedidos com claude-haiku-5-5 e auditoria de segurança
- **Ferramenta/modelo:** Claude Code (Opus) rodando `scripts/rodar_agente.py --modelo claude-haiku-5-5 --paralelo 5`
- **Pedido:** projeção de custo antes (parar acima de US$ 12), lote completo, distribuição das ações, divergências, auditoria independente de cada `enviar` e conferência de conta e código de barras. Sem commit do `predicoes.csv` (entra depois de conferir as colunas contra o enunciado).
- **Projeção:** US$ 0,0009 por pedido (avaliação dos 260) × 7.800 ≈ US$ 7,0; conferida de novo com 500 pedidos (US$ 7,03).
- **Resultado:** 7.800 pedidos, 0 falhas do agente (`--refazer-falhas` não foi necessário), 0 travas, US$ 7,05 (sem cache seriam US$ 18,67: 62% de economia), 2h55 de relógio (6,7 s por pedido, 5 em paralelo).
- **Ações:** enviar 3.905 (50,1%), pedir_informacao 1.945 (24,9%), escalar 1.950 (25,0%). O treino tem 50% / 25% / 25%. O decisor por regras nos mesmos 7.800 dá exatamente a mesma distribuição.
- **Divergências IA × regras: 0** (ação, protocolo e arquivo iguais nos 7.800). Por ser um resultado bom demais, foi conferido por fora: todos os rastros são do Haiku (4,7 turnos em média) e a decisão final é sempre a que o modelo registrou. Os 7.800 seguem os mesmos modelos de frase do treino, onde as regras acertam 200/200; o ganho do agente aparece nos textos fora do padrão (reescritos: 59/60 contra 32/60).
- **Textos:** o de enviar e o de escalar são sempre os do código; nos de pedir_informacao, 261 dos 1.945 textos do modelo citavam algo da busca e foram trocados pelo texto padrão.
- **Auditoria de segurança (script independente):** lê direto o parquet, a planilha do cadastro e o remetente de cada pedido, sem usar `Ferramentas`, `checar_permissao` nem a trava. Para os 3.905 `enviar`: o protocolo existe e é único, o arquivo é o do registro, o registro é confiável, e a área do solicitante (relida da planilha) tem permissão (folha só para RH e Finanças; demais, só a área dona do CC, ou do CC padrão do fornecedor quando o pagamento não tem CC). **0 violações.** Nas 7.800 linhas: nenhuma sequência de 20+ dígitos, nenhum padrão banco/agência/conta, nenhuma conta ou código de barras do registro citado, nenhuma resposta com mais de 5 linhas. **0 problemas.**
- **Controle negativo:** numa cópia adulterada (um protocolo de outra área, um registro não confiável, uma conta inteira no texto), a auditoria acusou os 3.
- **O que saiu certo:** <preencher após revisar>
- **Correções feitas por mim:** <preencher após revisar>

### 2026-12-15 — Achados do meu teste manual no chat (Henrique, Jurídico, motor Haiku)
- **Ferramenta/modelo:** Claude Code (Opus) corrigindo; teste real com claude-haiku-5-5.
- **Origem:** no meu teste manual na página (visão do financeiro, motor Claude Haiku), Henrique Sales pediu "olá, preciso de um comprovante, de um pagamento via ted para Praça Logística ME". O agente pediu informação. Henrique respondeu "o mais recente", e o agente escalou por falha (limite de 8 turnos, US$ 0,0053). Encontrei três problemas.
- **1. Bug na junção da conversa:** o chat juntava as mensagens num texto só ("…ME\nComplemento: o mais recente") e o extrator lia esse texto. O rótulo vazou para o nome: `fornecedor_citado="Praça Logística ME Complemento"`.
  - Correção: cada mensagem é lida sozinha (`pedidos.extrair_conversa`). O pedido original é a base. As respostas completam data, valor, forma, "mais recente" e referência relativa, e só dão o fornecedor se o original não tinha.
  - O texto juntado continua indo ao modelo e ao rastro, mas o extrator nunca o lê.
  - Testado com "o mais recente", "foi em 19/08" e "o valor foi 10.764,25".
- **2. Não havia como pedir "o mais recente":**
  - Correção na ferramenta: `buscar_pagamentos(mais_recente=True)` devolve só o pagamento de data mais recente entre os que batem com os filtros (no empate, devolve os empatados).
  - Decisão do Claude Code para minha revisão: se um registro não confiável tiver data igual ou mais nova que o confiável mais recente, ele volta junto, e o caso escala. Assim o "mais recente" nunca pula silenciosamente um registro duvidoso.
  - No prompt de sistema: "o mais recente", "o último" e "o mais novo" não são referência relativa como "ontem".
  - Nas regras, o extrator marca `mais_recente`, e o decisor usa o mesmo parâmetro.
  - Depois seguem `checar_permissao` e a trava. Se o pagamento for de outra área, o caso escala com texto neutro.
- **3. Texto de pedir_informacao escrito pelo modelo:** o texto dizia "Encontramos mais de um pagamento TED", ou seja, revelava o que a busca achou e feria a regra de sigilo.
  - Correção: o texto passa a ser sempre montado pelo código (`rascunho_pedir_informacao` com `politica.o_que_falta`), dizendo só o que falta a partir dos campos do pedido, como já acontecia com enviar e escalar.
  - O texto do modelo fica só no rastro (`decisao_do_modelo`).
- **Testes novos (modelo falso):**
  - junção sem rótulo, no extrator e no chat, com regras e com IA;
  - `_mais_recentes` (empate, não confiável mais novo, sem data, nenhum confiável);
  - agente com `mais_recente` enviando;
  - "o último" pedido por outra área escalando com texto neutro;
  - texto de pedir do código, com o do modelo no rastro.
- **Teste real com o Haiku, base real, US$ 0,012 no total:**

  | Conversa | Resultado |
  |---|---|
  | Henrique + "o mais recente" | enviar PAG-2026-130757 (TED, 25/09/2026, R$ 4.336,54) |
  | Henrique + "foi em 19/08" | enviar PAG-2026-112630 |
  | Henrique + "o valor foi 10.764,25" | enviar PAG-2026-112630 |
  | Aline (Tech): "o último pagamento que fizemos pra Praça Logística" | escalar com texto neutro |
  | Henrique: "o mais novo… acho que foi pix" | enviar PAG-2026-147920 |
  | Henrique: TED "que saiu ontem" | escalar |

  - As regras dão as mesmas 6 respostas.
  - Na 1ª volta, o texto do modelo ("Encontrei mais de um pagamento TED…") ficou só no rastro.
- **Regras sem regressão:** treino 200/200; reescritos 32/60 (igual a antes). Nenhum dos 8.000 pedidos usa "mais recente", "último" ou "mais novo".
- **predicoes.csv:**
  - Os 1.945 textos de pedir_informacao mudam se forem remontados pelo código, sem chamar a API: todos pedem "a data ou o valor exato do pagamento".
  - O texto remontado é idêntico ao do decisor por regras nos 1.945.
  - Ações, protocolos e arquivos não mudam.
- **O que saiu certo:** <preencher após revisar>
- **Correções feitas por mim:** <preencher após revisar>
- **Como validei:** `pytest` (268) e `ruff check`; `scripts/avaliar.py` (treino e reescritos); teste real curto com o Haiku pelo `chat.atender`.

### 2026-12-15 — Achado do meu teste manual: "o mais antigo" escalava (ordem generalizada)
- **Ferramenta/modelo:** Claude Code (Opus) corrigindo; teste real com claude-haiku-5-5.
- **Origem:** no meu teste manual, Henrique pediu "o mais antigo" e o caso escalou, porque só tínhamos ensinado "o mais recente". Pedi para generalizar em vez de tratar frase a frase.
- **Correção:**
  - `buscar_pagamentos(mais_recente=True)` virou `buscar_pagamentos(ordem="mais_recente" | "mais_antigo")`, com as mesmas regras nos dois sentidos:
    - só confiáveis;
    - no empate de data, devolve os empatados;
    - se um registro não confiável está no extremo ou além dele, volta junto e o caso escala.
  - Uma ordem desconhecida é recusada (`ValueError` na ferramenta, erro de ferramenta para o agente).
  - O campo do pedido virou `ordem`.
- **Expressões:** "o mais recente / o último / o mais novo" e "o mais antigo / o primeiro / o mais velho", no prompt do agente e no extrator das regras.
  - Decisão do Claude Code para minha revisão: "primeiro" e "último" não contam como ordem quando abrem um período ou uma data ("a primeira semana de março", "o último dia do mês", "primeiro de abril").
  - Para isso, o extrator procura a ordem no texto original, porque o "de abril" já pode ter sido consumido.
  - Efeito colateral conservador: "o último de março" não é lido como ordem e cai no caminho normal (pedir ou escalar), nunca num envio errado.
- **Testes com o modelo falso:**
  - `_no_extremo` nas duas ordens (empate, não confiável no extremo e do outro lado, sem data, nenhum confiável);
  - ordem inválida;
  - extrator com as 6 expressões e 4 períodos que não são ordem;
  - chat com "o mais antigo" como resposta;
  - agente enviando nas duas ordens;
  - outra área escalando com texto neutro nas duas ordens.
  - Integração na base real: Henrique + "o mais recente", "o mais antigo", "o primeiro", "foi em 19/08" e "o valor foi 10.764,25".
- **Teste real com o Haiku (base real, US$ 0,0099):**

  | Conversa | Resultado |
  |---|---|
  | Henrique + "o mais antigo" | enviar **PAG-2026-006583** (TED, 14/01/2026, R$ 6.697,51) |
  | Henrique + "o primeiro" | o mesmo |
  | Henrique + "o mais recente" | PAG-2026-130757 |
  | Aline (Tech) + "o primeiro pagamento… pra Praça Logística ME" | escalar com texto neutro |
  | Henrique + "o mais velho de agosto" | escalar: em 06/08 há um registro não confiável empatado com um confiável, e a proteção funcionou de verdade |

  - As regras dão as mesmas 5 respostas.
  - Na "primeira semana de setembro", o Haiku buscou o período de 01 a 07/09, não achou nada e escalou. As regras leem só "setembro" e pedem informação. Nenhum dos dois envia errado.
- **7.800 pedidos:** com o código novo, o decisor por regras dá 0 diferenças de ação, protocolo e arquivo em relação ao `predicoes.csv`. Nenhum pedido usa palavra de ordem.
- **O que saiu certo:** <preencher após revisar>
- **Correções feitas por mim:** <preencher após revisar>
- **Como validei:** `pytest` (296, com integração) e `ruff check`; comparação das regras com o `predicoes.csv` nos 7.800; teste real curto com o Haiku.

### 2026-12-15 — Mais autonomia do agente para critérios de escolha (o código só verifica)
- **Ferramenta/modelo:** Claude Code (Opus) implementando; teste real com claude-haiku-5-5.
- **Pedido (meu):** em vez de ensinar frase a frase ("o mais recente", depois "o mais antigo"…), dar ao agente ferramentas gerais e um princípio. O modelo interpreta o critério; o código só verifica.
- **O que mudou:**
  - **Busca geral:** `buscar_pagamentos` aceita `ordenar_por` (data ou valor) e `sentido` (crescente ou decrescente).
    - Devolve o total encontrado e até 15 pagamentos na ordem pedida, cada um com protocolo, data, valor, forma, confiável e CC.
    - Não devolve nada da conta (nem o final) nem do código de barras.
    - O parâmetro `ordem` (antes `mais_recente`) saiu.
  - **Prompt:** as listas de frases deram lugar a um princípio. Se o pedido traz um critério de escolha (o mais recente, o maior, o penúltimo, o pix de julho…), o modelo o interpreta e o aplica com a busca: ordenação para critério de ordem, filtros para critério de filtro.
    - Se o critério aponta um pagamento, o modelo envia e registra o critério.
    - Se não deixa um só, pergunta.
    - A regra "vários pagamentos → pedir_informacao" agora vale só quando o pedido não traz critério que desempate.
  - **Verificação em código** (`politica.problemas_da_escolha`, chamada pela trava final). Quando o escolhido veio de uma busca com vários pagamentos:
    - o critério precisa estar registrado e a busca precisa estar ordenada;
    - nenhum registro não confiável pode vir antes do escolhido nessa ordem nem empatar com ele;
    - nenhum outro pagamento pode empatar com o escolhido.
    - A conferência usa a lista inteira da busca, não só os 15 que o modelo viu.
    - Continuam valendo os itens de antes: pagamento vindo da busca, confiável, permitido; texto montado pelo código.
    - O critério entra na justificativa ("Critério: o penúltimo: data decrescente, 2º").
  - **Correção na conversa:** a resposta mais nova substitui o campo correspondente.
    - "não, foi pix" troca a forma.
    - "não, era o de julho" troca o mês e anula a data dita antes.
    - Um valor exato anula o aproximado, e vice-versa.
  - **As regras (sem IA)** ficam só com data, valor e forma, como você pediu: o extrator deixou de ler "o mais recente" e afins.
- **Decisões do Claude Code para minha revisão:**
  1. Depois de um `enviar`, a conversa do chat fica aberta para correção (é o que permite "o mais recente" e depois "não, foi pix"). Ela fecha ao escalar ou ao chegar a 3 decisões; outro pedido vai por "Nova conversa". A página mostra a dica.
  2. Registros sem o campo da ordenação (data ou valor vazios) não têm posição na ordem e não contam como extremo. Sem isso, o caso esperado "não, foi pix" → PAG-2026-147920 escalaria por causa do PIX sem data PAG-2026-049096 (não confiável).
  3. Toda escolha entre vários precisa de uma busca ordenada. Um critério de filtro ("o pix de julho") precisa deixar um único pagamento depois dos filtros.
- **Achado no teste real:** na primeira rodada, o Haiku escolheu certo em 4 casos, mas não preencheu o campo `criterio`, que era opcional. A verificação em código bloqueou os 4 envios, como devia. Correção: `criterio` virou obrigatório em `registrar_decisao` (vazio quando não há escolha). Na segunda rodada, os 10 casos saíram certos.
- **Teste real com o Haiku (base real, US$ 0,0238 na segunda rodada):**

  | Caso | Resultado |
  |---|---|
  | Henrique + "o mais antigo" | **PAG-2026-006583** |
  | Henrique + "o de maior valor" | **PAG-2026-065389** |
  | Henrique + "o de menor valor" | escalar (o menor é PAG-2026-027096, R$ 0,00, não confiável) |
  | Henrique + "o penúltimo" | **PAG-2026-126762** |
  | Henrique + "o mais recente" e depois "não, foi pix" | PAG-2026-130757 e depois **PAG-2026-147920** |
  | Livre: "segundo TED de agosto" | escalar (o 2º é PAG-2026-107931, não confiável) |
  | Livre: "maior pix de setembro" | PAG-2026-121344 |
  | Livre: Aline (Tech), "o mais recente" | escalar com texto neutro |
  | Livre: "o pix de julho" (3 em julho) | pedir_informacao |
  | Livre: "da semana passada" | escalar |

  - As regras pedem informação nos casos com critério, como esperado.
- **Testes com o modelo falso:**
  - ordenação e vazios no fim;
  - `problemas_da_escolha` em 14 situações;
  - ordenação inválida;
  - agente escolhendo com critério (mais recente, mais antigo, maior, penúltimo);
  - bloqueio sem critério ou sem ordenação;
  - correções na conversa;
  - conversa aberta depois do envio;
  - outra área escalando com texto neutro.
  - Integração na base real com o modelo falso: os 5 casos esperados, e um modelo que "ignora" o registro de R$ 0,00 e escolhe o menor confiável é barrado pela trava.
- **Avaliação nos 260 com o Haiku:** treino 200/200 (protocolo e arquivo 100/100); reescritos 59/60 (o erro restante é o mesmo PED-0602, "Panpa"); 0 envios indevidos, 0 travas, 0 falhas; US$ 0,249.
- **7.800:**
  - Regras com o código novo: 0 diferenças de ação, protocolo e arquivo em relação ao `predicoes.csv`.
  - Agente novo (Haiku) nos 1.945 pedir_informacao (onde a liberdade nova atua) mais uma amostra de 150 enviar e 150 escalar: **2.245 de 2.245 com a mesma ação**; protocolo e arquivo iguais nos 150 enviar; 0 travas, 0 falhas; US$ 3,06, 48 min. Nenhum pedido dos 7.800 traz critério de escolha, e o agente não passou a escolher por conta própria onde antes perguntava.
- **O que saiu certo:** <preencher após revisar>
- **Correções feitas por mim:** <preencher após revisar>
- **Como validei:** `pytest` (305, com integração) e `ruff check`; `scripts/avaliar.py --agente claude-haiku-5-5`; regras nos 7.800; agente na amostra dos 7.800; teste real curto com o Haiku.
