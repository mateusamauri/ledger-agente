# Extração dos pedidos por regras

> Gerado por `scripts/extrair_pedidos.py` em 14/12/2026 11:06.

## Leitura

- 8000 pedidos: csv 3000, email 2000, slack 3000.
- Solicitante encontrado no cadastro: 8000 (100.0%).
- Área informada (coluna do CSV ou assinatura do e-mail) igual à do cadastro: 8000 (100.0%). A área usada é sempre a do cadastro.

## Cobertura

**Lidos por regras, sem sobra:** 8000 de 8000 (100.0%). Um pedido só conta como lido se, depois de aplicar todas as regras, não sobra no texto número, nome de mês ou palavra com maiúscula desconhecida.

| Campo | Pedidos com o campo | % |
|---|---:|---:|
| fornecedor_citado | 7500 | 93.8% |
| data | 2572 | 32.1% |
| mes | 4772 | 59.6% |
| valor_exato | 5100 | 63.8% |
| valor_aproximado | 500 | 6.2% |
| forma | 1045 | 13.1% |
| referencia_relativa | 100 | 1.2% |
| folha | 500 | 6.2% |
| data_iso | 551 | 6.9% |

Conferência com a análise anterior:

| Item | Esperado | Obtido |
|---|---:|---:|
| pedidos | 8000 | 8000 |
| folha | 500 | 500 |
| data_iso | 551 | 551 |
| valor_aproximado | 500 | 500 |
| referencia_relativa | 100 | 100 |

## Não lidos pelas regras (vão para o modelo de linguagem)

Nenhum. Todos os pedidos seguem um dos modelos de frase cobertos pelas regras. O caminho para o modelo de linguagem continua existindo para textos novos.
