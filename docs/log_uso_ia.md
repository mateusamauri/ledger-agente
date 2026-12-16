# Log de uso de IA

Resumo do uso de IA no projeto.

## Ferramentas usadas

| Ferramenta | Para quê |
|---|---|
| **Claude Code** (modelo Claude Opus) | escreveu o código, os testes e a documentação a partir dos meus prompts; rodou os scripts, a avaliação e o lote |
| **Claude no chat** (claude.ai), como revisor | revisou as entregas de cada fase junto comigo |
| **API do Claude** (`claude-haiku-5-5`) | é o modelo do próprio Ledger: decide os pedidos no simulado, no lote e no chat |

Os prompts principais estão em [prompts.md](prompts.md).

## Sugestões da IA: aceitas e rejeitadas

| Sugestão | Decisão | Por quê |
|---|---|---|
| Explicar ao solicitante o motivo do escalar ("o pagamento é de um CC de outra área") | **rejeitada** | Confirmaria a quem não tem permissão que o pagamento existe. Virou um texto único para tudo que depende da busca. |
| Texto de pedir informação com a contagem ("encontramos N pagamentos") | **rejeitada** | A contagem incluía pagamentos de outras áreas. |
| "Como decidi" visível para quem pede, no chat | **rejeitada** | Mostrava o que a busca achou, inclusive de outra área. Virou visão do financeiro, só para a área Finanças. |
| Texto de envio montado pelo código, não pelo modelo | aceita | O modelo escrevia 6 linhas em 16 pedidos, e a trava barrava envios certos. |
| Renomear o campo `no_cadastro` para `cadastrado` | aceita | O modelo lia `no_` como negação e escalava sem buscar. |
| Ensinar "o mais recente", depois "o mais antigo", frase a frase (parâmetro `mais_recente`, depois `ordem`) | aceita e depois **substituída** por mim | Cada frase nova viraria uma regra nova. Troquei por ferramentas gerais (ordenação) e verificação em código. |
| Campo `criterio` obrigatório ao registrar a decisão | aceita | Sem ele, o código não tem como conferir uma escolha entre vários pagamentos. |
| Registros sem data ou valor não contam como extremo de uma ordenação | aceita | Sem isso, "não, foi pix" escalaria por causa de um PIX sem data. |
| Conversa do chat aberta depois de um envio, para correção | aceita | Permite "o mais recente" seguido de "não, foi pix". |
| Base sintética de teste em vez de uma cópia da base real | aceita | Não mostra dado de ninguém nos testes do chat e nas capturas. |
| Resumo da busca calculado pelo código, para os 8 pedidos que falharam na rodada final | **adiada** | Mudaria o agente perto do prazo. Ficou como próximo passo em `arquitetura.md`. |
| Rodar de novo os 7.800 depois dessa correção | **rejeitada** | Mantive o arquivo com 8 escalações do lado seguro (0,1%). |
| Rodar de novo os 2.245 da amostra com o código final | aceita | Para os 7.800 virem todos da mesma versão do agente. |

## Principais etapas

| Data | Etapa | Resultado |
|---|---|---|
| 13/12 | Esqueleto do projeto | estrutura, `pyproject.toml`, `.gitignore` com a base e o `.env` fora do git |
| 14/12 | Leitores e base canônica | 149.997 registros de 175 arquivos; os 48 rodapés batem em contagem e soma; 147.206 protocolos únicos |
| 14/12 | Extração dos pedidos | 8.000 pedidos de CSV, Slack e e-mail; área sempre do cadastro |
| 14/12 | Ferramentas, política e regras | regras 200/200 no treino; 60 pedidos reescritos em linguagem livre como teste de robustez |
| 14/12 | Agente com IA (Haiku) | 1ª rodada 186/200 e 51/60; duas causas de interface corrigidas → 200/200 e 59/60, 0 envios indevidos |
| 14/12 | Sigilo da resposta | o texto ao solicitante deixou de depender da busca (achado na revisão) |
| 14/12 | Chat (API FastAPI e página própria) | mesma decisão e mesma trava do lote; identidade por login |
| 15/12 | Lote dos 7.800 | 0 travas, 0 violações na auditoria; agente e regras concordaram em 100% |
| 15/12 | Autonomia para critérios de escolha | o modelo interpreta "o mais antigo", "o maior", correções; o código verifica a escolha |
| 15/12 | Rodada final e entregáveis | 8.000 linhas no `predicoes.csv`; 8 pedidos (0,1%) escalaram por falha, do lado seguro |
| 15/12 | Achados dos testes manuais no chat | nome sem sufixo, protocolo, busca repetida, valores por extenso; treino 200/200 e reescritos 59/60 mantidos |
| 15/12 | Limpeza final | Docker removido (nunca testado), justificativas limpas, documentos enxutos |
