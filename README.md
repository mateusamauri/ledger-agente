# Ledger — agente de comprovantes

Case Next AI · Grupo OLX. O **Ledger** é um agente de IA com ferramentas que lê cada pedido de comprovante de pagamento e decide `enviar`, `pedir_informacao` ou `escalar`. A IA entende e decide; as ferramentas garantem as regras; uma trava em código impede enviar a quem não pode receber.

## Resultados

| O quê | Resultado |
|---|---|
| Base lida | 149.997 registros de 175 arquivos (XML, TXT, XLSX); os 48 rodapés batem em contagem e soma |
| Simulado: 200 de treino / 60 reescritos em linguagem livre | Haiku **200/200** / **59/60**; regras 200/200 / 33/60; **0 envios indevidos** |
| `saida/predicoes.csv` | 8.000 pedidos: enviar 4.005, pedir_informacao 1.987, escalar 2.008 |
| Padrão do CSV de treino | acao + Protocolo + Arquivo iguais ao gabarito em **195 de 200**; os 5 restantes listam candidatos que a base não tem (registro perdido ou sem data) |
| Auditoria independente | 4.005 envios com **0 violações**; nenhuma conta completa, código de barras ou resposta com mais de 5 linhas |
| Custo | US$ 0,00097 por pedido (R$ 0,0056); US$ 7,79 nos 8.000 |

**Protocolo e Arquivo** seguem o CSV de treino: no `enviar`, o comprovante enviado; no `escalar` por outra área ou folha, o pagamento encontrado; no `pedir_informacao` com 2 ou mais pagamentos possíveis, os protocolos candidatos separados por " | " (os 6 primeiros e "..."), com Arquivo vazio; nos demais casos, vazios. A resposta ao solicitante continua neutra: só o `enviar` entrega comprovante.

## Onde colocar a base
A base **não** está no repositório. Descompacte `base_candidato.zip` em `data/base_candidato/` (com `comprovantes/`, `pedidos/`, `treino/`, `centros_de_custo.xlsx`, `dicionario_layouts.md` e `politica_atendimento.md`).

## Como rodar do zero
Requer Python 3.11+. Copie `.env.example` para `.env` e preencha `ANTHROPIC_API_KEY`.
```bash
python -m venv .venv
.venv\Scripts\activate        # no Linux/Mac: source .venv/bin/activate
pip install -e ".[api]" pytest ruff

python scripts/construir_base.py      # base em data/processado/ (~1,5 min)
python scripts/extrair_pedidos.py     # pedidos estruturados (usados pela auditoria)
python scripts/avaliar.py --agente claude-haiku-5-5   # simulado: 200 + 60 (~US$ 0,25)
python scripts/rodar_agente.py --modelo claude-haiku-5-5 --paralelo 5   # saida/predicoes.csv (~US$ 8, retomável)
python scripts/auditar_predicoes.py   # auditoria independente do arquivo final
python -m pytest
ruff check .
```

## Chat
- Abra com `python scripts/servidor.py` e acesse http://127.0.0.1:8000.
- A pessoa pede o comprovante e o Ledger decide na hora, com a mesma decisão e a mesma trava do lote.
- Com `ANTHROPIC_API_KEY`, usa o Claude (Haiku); sem a chave, usa as regras.
- O "Como decidi" (ferramentas, trava, custo) aparece só para quem é da área Finanças.

| Envio (visto por alguém de Finanças, com o "Como decidi") | Escalado (pagamento de outra área) |
|---|---|
| ![Envio](docs/img/chat_envio.png) | ![Escalado](docs/img/chat_escalar.png) |

As capturas usam a base sintética de teste (pessoas, fornecedores e pagamentos inventados).

## Dados novos
1. Copie os arquivos novos para `data/base_candidato/comprovantes/` (ou a pasta em `ENTRADA_PAGAMENTOS`).
2. Rode `python scripts/atualizar_base.py`: lê só o que é novo e publica se os invariantes passarem.
3. Saída 0 = ok; 1 = arquivo em quarentena; 2 = bloqueada (a base anterior continua no ar). O motivo fica em `data/processado/qualidade_dados.md`.
4. Rode `rodar_agente.py` de novo: os pedidos já decididos são pulados.
5. O agente e o chat percebem a base nova sem reiniciar; agende o passo 2 (cron ou Agendador de Tarefas).

## Organização das pastas

| O enunciado pede | Onde está |
|---|---|
| Dados de entrada | `data/base_candidato/` (fora do git) |
| Tratamento | `src/agente_comprovantes/tratamento/`: `ingestao/`, `normalizacao.py`, `base.py`, `atualizacao.py`, `cadastro.py`, `relatorio.py`; relatório em [docs/qualidade_dados.md](docs/qualidade_dados.md) |
| Agente | `src/agente_comprovantes/agente/`: `pedidos.py`, `ferramentas.py`, `politica.py`, `resposta.py`, `agente.py`, `llm/` |
| Chat (porta de entrada) | `src/agente_comprovantes/`: `api.py`, `chat.py`, `static/`; `demo.py` é a base sintética dos testes do chat |
| Testes | `tests/` (pytest); `tests/dados/pedidos_reescritos.csv` são os 60 pedidos em linguagem livre |
| Resultados | `saida/predicoes.csv` e `saida/execucoes.jsonl` (só números agregados) |

## Decisões de política
| Situação | Ação |
|---|---|
| Folha pedida por área fora de RH e Finanças | escalar (regra 1, antes de tudo) |
| Nenhum candidato, fornecedor inexistente, "saiu ontem" | escalar (regra 5) |
| Vários pagamentos diferentes, com pelo menos 1 da área do solicitante | pedir_informacao (regras 3 e 6) |
| Vários pagamentos diferentes, todos de outra área | escalar |
| Um pagamento, área dona do CC = área do solicitante | enviar |
| Um pagamento, de outra área | escalar (regra 2) |
| Registro sem CC | usar o CC padrão do fornecedor; fornecedor fora do cadastro e sem CC → escalar |
| Registro sem protocolo, com CC inválido ou marcado como não confiável | escalar |
| Diferença de valor só por erro de vírgula (x100) comprovado por outra cópia | tratar como o mesmo valor |
| Pedido com critério de escolha que deixa um só pagamento ("o mais antigo", "o de maior valor") | enviar, se o escolhido for confiável e permitido e nenhum registro não confiável estiver à frente dele ou empatado (ver [docs/arquitetura.md](docs/arquitetura.md)) |
| Nome sem sufixo com mais de um fornecedor no cadastro ("Praça Logística": ME, Ltda e S.A.) | pedir_informacao: o Ledger pergunta qual, listando os nomes do cadastro (nunca nomes que só aparecem nos pagamentos) |
| Pedido de vários comprovantes de uma vez | pedir_informacao: um comprovante por pedido; o Ledger pergunta qual |
| Pedido que cita o protocolo ("PAG-2026-000123") | busca pelo protocolo, com as mesmas checagens; protocolo de outra área ou inexistente → escalar com o mesmo texto neutro |
| A área do solicitante | vem sempre do **cadastro**, nunca do texto do pedido nem da assinatura |

## Fora de escopo
- Comprovantes em PDF ou imagem (vão para a quarentena) e o envio do arquivo em si (o Ledger aponta protocolo e arquivo).
- Chamados numa ferramenta de atendimento, SSO real, carga em tempo real e roteamento Haiku → Sonnet.

## Limitações e o que não foi testado
1. **8 pedidos (0,1%) escalaram por falha do agente** na rodada final, do lado seguro: com mais de 15 resultados, o modelo tenta ver todos os pagamentos e esgota os turnos. A correção proposta é um resumo da busca calculado pelo código.
2. **A busca repetida ficou rara, mas ainda acontece:** no caso mais difícil testado, 3 de 25 escalaram, sempre do lado seguro.
3. **O Haiku varia entre execuções:** os mesmos 2.245 pedidos tiveram 0 falhas numa rodada e 7 na outra. O que garante as regras é a trava em código.
4. **Não testados:** Sonnet (custo estimado) e modelos da OpenAI e do Google (só preços).
5. **Uma instância só:** as sessões do chat ficam em memória.

## Documentos
- [docs/arquitetura.md](docs/arquitetura.md): componentes, alternativas descartadas, intervenção humana e escolha do modelo.
- [docs/qualidade_dados.md](docs/qualidade_dados.md): cada defeito da base, o tratamento e o destino.
- [docs/custo.md](docs/custo.md): custo real, projeção mensal e comparação com o tempo humano.
- [docs/log_uso_ia.md](docs/log_uso_ia.md): uso de IA, prompts, sugestões aceitas e rejeitadas.
- [docs/prompts.md](docs/prompts.md): os prompts principais usados com o Claude Code.
