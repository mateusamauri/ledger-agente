# Prompts principais

Os prompts que dirigiram o Claude Code, fase a fase. O resumo do uso de IA está em [log_uso_ia.md](log_uso_ia.md). Os nomes de pessoas e fornecedores citados são da base fictícia do case.

## Fases

| Fase | O que pedi | O que saiu |
|---|---|---|
| 0. Projeto | Estrutura de pastas, `pyproject.toml`, `.gitignore`, `.env.example` e modelo do log de uso de IA, sem lógica. | Esqueleto do projeto; a base fica em `data/`, fora do git. |
| 1. Leitura e base canônica | Leitores tolerantes de XML, TXT e Excel, marcas de qualidade em vez de descarte, dedup com a 2ª via, rodapés conferidos. | 149.997 registros lidos, 48 de 48 rodapés batendo, 500 pares de vias; relatório `qualidade_dados.md`. |
| 2. Pedidos | Ler CSV, Slack e e-mail num formato único e extrair fornecedor, data, mês, valor, forma, folha e "ontem". | Os 8.000 pedidos lidos por regras; área sempre do cadastro. |
| 3. Ferramentas e política | `identificar_fornecedor` com duas faixas de similaridade, `buscar_pagamentos`, `checar_permissao`, trava final e decisor por regras; 60 pedidos reescritos em linguagem livre. | Regras: 200/200 no treino, 0 envios indevidos; 32/60 nos reescritos. Corrigi um corte de similaridade errado no log. |
| 4. Agente com IA | Laço de tool use com o SDK oficial, rastros, cache de prompt, avaliação nos 260 antes do lote. | Haiku: 200/200 e 59/60 após duas correções; lote dos 7.800 com 0 travas e 0 envios indevidos. |
| 4B. Dados novos | Carga incremental com manifesto, quarentena, invariantes como portão, versão da base em cada decisão. | `atualizar_base.py`: incremental igual ao completo, troca de base sem reiniciar. |
| 4C. Chat | Um chat onde a pessoa pede e o agente decide na hora, com a mesma decisão e a mesma trava do lote; identidade do login. | Conversa com pedir informação e até 3 voltas; escalados vão para a fila humana. |
| 4D. API e página | API FastAPI como porta de entrada e página própria em HTML/CSS/JS, com sigilo testado. | Endpoints, sessão por cookie, "Como decidi" só para Finanças. |
| 2a. Ordem | Trocar "o mais recente" por um parâmetro de ordem geral. | "O mais antigo" e "o mais recente" resolvidos pela busca ordenada. |
| 2b. Autonomia com verificação | O modelo interpreta o critério de escolha; o código só verifica. | Critério obrigatório no envio; 200/200 e 59/60 mantidos; nenhuma ação mudou nos 2.245 re-rodados. |
| 2c. Rodada final | Rodar os 7.800 com o código final e decidir sobre as falhas. | 8 pedidos (0,1%) escalaram por falha, do lado seguro; ficaram registrados como limitação. |
| Achados do teste manual | Nova chance para erro de preenchimento, busca repetida, fornecedor sem sufixo, protocolo como filtro, textos de pedir e de folha. | 200/200 e 59/60 mantidos; 0 envios indevidos; só textos mudaram no `predicoes.csv`. |
| 5. Entregáveis | Colunas do case, auditoria independente, arquitetura, custo, README e log. | `predicoes.csv` com 8.000 linhas auditado (0 violações); documentos enxugados ao que o case pede. |
| 4. Modelo local (Ollama) | Adaptador para rodar o agente com um modelo local, sem o dado sair da empresa. | Removido: nunca foi testado (o Ollama não estava instalado). |
| 4B. Docker | Imagem com os comandos de atualizar a base e de abrir o chat. | Removido: nunca foi testado (o Docker não estava instalado). |
| 4C. Streamlit | Primeira versão do chat em Streamlit. | Removido: substituído pela API FastAPI e pela página própria (4D). |
| 4C. Demonstração | Roteiro e script com base sintética para mostrar o chat e a chegada de dado novo ao vivo. | Removido: não haverá demonstração ao vivo. A base sintética ficou só para os testes. |

## Prompt 1 — Leitura e base canônica (fase mais importante)

O texto está como foi usado. O "CLAUDE.md" citado é o arquivo de contexto do Claude Code, que ficou fora do repositório. A meta de rodapés foi corrigida depois: são 48 de 48 batendo.

```text
Implemente os leitores em src/agente_comprovantes/ingestao/ e a padronização em normalizacao.py,
seguindo os "Fatos da base" do CLAUDE.md:
- Leitura tolerante: reparar blocos XML, recuperar linhas TXT com separador faltando ou
  duplicado, detectar o cabeçalho do Excel em qualquer linha e ler todas as abas, exceto aux.
- Para cada registro, guardar: arquivo, linha ou aba, formato de origem, campos brutos e campos
  padronizados.
- Marcas de qualidade por registro, em vez de descartar: sem_protocolo, cc_ausente, cc_invalido,
  cnpj_invalido, data_invalida, valor_suspeito_x100, linha_truncada, fornecedor_fora_cadastro...
- Correção só com evidência (por exemplo, um CNPJ errado vira certo quando o nome bate exatamente
  com o cadastro). Toda correção fica registrada.
- Deduplicação por protocolo: a 2ª via prevalece, e o arquivo apontado é o dela.
- Conferência dos rodapés TOTAL.

scripts/construir_base.py deve gerar data/processado/pagamentos.parquet (fora do git) e
docs/qualidade_dados.md, com as contagens de cada problema.

Testes em tests/ com casos pequenos montados à mão (um XML com & sem escape, uma linha TXT
grudada, um Excel com cabeçalho na linha 4, um par de vias) e um teste de integração que confere
as metas do CLAUDE.md (149.997 registros; 47 de 48 rodapés batendo; 500 pares de vias).

Pare ao final e me mostre o relatório de qualidade.
```

## Prompt 2b — Autonomia do agente, com o código verificando (15/12)

```text
Mudança de abordagem, a pedido meu: quero mais autonomia do agente para interpretar critérios de
escolha, com o código apenas verificando. Não trate frase a frase.

1. Ferramentas gerais: buscar_pagamentos devolve, para cada resultado, protocolo, data, valor,
   forma e se é confiável (sem conta nem código de barras), aceita ordenar por data ou valor
   (crescente/decrescente) e informa o total encontrado, para o modelo nunca ficar "rolando"
   resultados. Remova o parâmetro mais_recente se ele ficar redundante.
2. Prompt de sistema: troque as listas de frases por um princípio. Quando o pedido traz um
   critério de escolha (o mais recente, o mais antigo, o maior, o penúltimo, o pix de julho,
   etc.), interprete o critério, use a busca (com ordenação se ajudar) e, se o critério apontar
   UM pagamento entre os resultados, decida enviar e registre o critério usado na justificativa.
   Se o critério não deixar um único pagamento, pergunte. Revise as regras rígidas do prompt que
   impedem esse julgamento (ex.: "mais de um pagamento → pedir_informacao" vale só quando o
   pedido NÃO traz um critério que desempate).
3. Verificação em código (continua igual): o pagamento escolhido precisa estar entre os vistos
   na busca, ser confiável e permitido; passa pela trava; o texto continua montado pelo código.
   Se um registro não confiável estiver no extremo do critério ou empatado com o escolhido,
   escala.
4. Correção na conversa: a resposta mais nova da pessoa substitui o campo correspondente
   ("não, era o de julho").
5. Referências relativas a hoje (ontem, semana passada, mês passado) continuam escalando, como
   manda a política.
6. As regras (sem IA) podem continuar só com as datas, valores e formas de hoje: a diferença
   entre regras e agente é justamente essa.

Casos esperados (Henrique Sales, Jurídico, TED para Praça Logística ME): "o mais antigo" →
PAG-2026-006583; "o de maior valor" → PAG-2026-065389; "o de menor valor" → escala (o menor é um
registro não confiável de valor 0,00); "o penúltimo" → PAG-2026-126762 (17/09); "o mais recente"
e depois "não, foi pix" → PAG-2026-147920.
Testes com o modelo falso; teste real curto com o Haiku nesses casos e em 3 ou 4 frases livres
que você escolher; avaliação nos 260 para confirmar que nada piorou (treino 200/200, reescritos
≥ 59/60, zero envios indevidos); confirme que as ações dos 7.800 não mudariam. pytest, ruff,
registro no log de uso de IA e pare antes do commit.
```
