# Custo

Modelo: Claude Haiku (`claude-haiku-5-5`), US$ 0,10 por milhão de tokens de entrada e US$ 0,50 de saída (API da Anthropic, consulta em 15/12/2026). Cotação: PTAX de 15/12/2026, **R$ 5,7868** por dólar. Os números vêm dos rastros (`tokens` e `custo_usd` de cada pedido) e de `saida/execucoes.jsonl`.

## Quanto custou o exercício

| Execução | Pedidos | US$ | R$ |
|---|---:|---:|---:|
| Rodada final, que gerou o `predicoes.csv` (7.800 + 200 de treino) | 8.000 | 7,79 | 45,08 |
| Todo o projeto: rodada final, lote anterior, conferências, simulados e testes no chat | – | ~19 | ~110 |

O prompt de sistema e as ferramentas ficam em cache: sem ele, a rodada final custaria US$ 23,09 (economia de 66%).

## Custo por pedido

**US$ 0,00097 (R$ 0,0056) por pedido**, média da rodada final: 4,7 turnos e 5,1 s de modelo por pedido.

## Projeção mensal em produção (Haiku)

Conversas do chat com mais de uma volta custam mais; a coluna "com chat" soma 30%.

| Pedidos por mês | Só lote | Com chat (+30%) |
|---|---:|---:|
| 2.000 | US$ 1,94 (R$ 11) | US$ 2,52 (R$ 15) |
| 10.000 | US$ 9,70 (R$ 56) | US$ 12,61 (R$ 73) |
| 50.000 | US$ 48,50 (R$ 281) | US$ 63,05 (R$ 365) |

Fora da tabela: o servidor da API (pequeno, a base cabe em memória), o armazenamento dos rastros e o tempo de quem atende a fila humana.

## Horas de trabalho economizadas

**Premissa, não medida:** 5 minutos por pedido para alguém achar o comprovante, conferir a permissão e responder. Com o Ledger, só os escalados (~25% nesta base) passam por uma pessoa.

| Pedidos por mês | Horas sem o Ledger | Horas com o Ledger | Horas economizadas | Custo do modelo (com chat) |
|---|---:|---:|---:|---:|
| 2.000 | 167 h | 42 h | 125 h | R$ 15 |
| 10.000 | 833 h | 208 h | 625 h | R$ 73 |
| 50.000 | 4.167 h | 1.042 h | 3.125 h | R$ 365 |
