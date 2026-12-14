# Qualidade dos dados — comprovantes

> Gerado por `scripts/atualizar_base.py` em 2026-12-14 15:18:57 (47s). Versão da base **da84db09bb1fad83**; pagamentos até 2026-10-31. Não editar à mão: rode o script de novo.

## Parte 1 — Invariantes (portão de publicação)

Valem para qualquer base. Se uma falhar, a base nova **não** substitui a anterior.

| Invariante | Situação | Detalhe |
|---|:---:|---|
| nenhum registro some | ok | 149997 registros na base, 149997 lidos dos arquivos aceitos; 0 sem pagamento, 0 pagamentos sem registro |
| um protocolo aparece uma única vez em pagamentos | ok | 0 protocolos repetidos |
| rodapés conferidos e divergências listadas | ok | 48 de 48 rodapés conferidos; 0 divergentes (listados no relatório) |
| nenhum envio possível de pagamento não confiável | ok | 0 pagamentos confiáveis com marca impeditiva ou sem protocolo |

Rodapés divergentes: 0.

## Arquivos de entrada

175 arquivos: 172 ok, 3 parcial.

- **ok**: lido por inteiro; **parcial**: lido, mas parte do conteúdo se perdeu (ex.: arquivo cortado no meio); **quarentena**: não entra na base; **duplicado**: mesmo conteúdo de outro arquivo, entra uma vez só.

| Arquivo | Situação | Motivo |
|---|---|---|
| xml/pagamentos_jul_71.xml | parcial | 1 bloco(s) cortado(s) no fim, descartado(s) |
| xml/remessa_0705_1105.xml | parcial | 1 bloco(s) cortado(s) no fim, descartado(s) |
| xml/remessa_2403_2703.xml | parcial | 1 bloco(s) cortado(s) no fim, descartado(s) |

## Parte 2 — Retrato desta base

| Contagem | Valor |
|---|---:|
| registros lidos | 149.997 |
| pagamentos | 148.156 |
| confiaveis | 141.580 |
| rodapes | 48 |
| rodapes batendo | 48 |
| pares de vias | 500 |
| copias outro arquivo | 902 |
| copias mesmo arquivo | 439 |
| protocolos duplicados | 1.841 |
| protocolos unicos | 147.206 |
| sem protocolo | 950 |
| pagamentos fora cadastro | 1.265 |
| registros folha | 4 |
| grafias forma | 12 |
| valor suspeito x100 | 102 |
| cc vazio | 1.605 |
| conflitos entre copias | 0 |
| linhas vazias txt | 98 |
| linhas txt separador faltando | 93 |
| linhas txt separador duplicado | 68 |
| linhas fixas truncadas | 64 |
| xml amp sem escape | 422 |
| xml tags sem fechamento | 6 |
| xml registros perdidos | 3 |

CC vazio conta só o centro de custo realmente vazio; outros 526 vêm sem hífen (`CCMKT01`) e são padronizados porque o código existe no cadastro.

### Leitura por formato

| Formato | Registros |
|---|---:|
| excel | 50.008 |
| txt_fixo | 15.000 |
| txt_pipe | 14.999 |
| txt_pv | 20.000 |
| xml_v1 | 27.481 |
| xml_v2 | 22.509 |
| **total** | **149.997** |

**EXCEL** — ocorrências de leitura:

- `aba_aux_ignorada`: 9
- `abas_lidas`: 49
- `cabecalho_na_linha_1`: 10
- `cabecalho_na_linha_2`: 7
- `cabecalho_na_linha_3`: 5
- `cabecalho_na_linha_4`: 10
- `cabecalho_na_linha_5`: 17
- `linha_vazia`: 65

**TXT** — ocorrências de leitura:

- `cabecalho_repetido`: 9
- `encoding_cp1252`: 8
- `encoding_utf-8`: 42
- `layout_fixo`: 15
- `layout_pipe`: 15
- `layout_pv`: 20
- `linha_fixa_truncada`: 64
- `linha_vazia`: 98
- `reparo_separador_duplicado`: 68
- `reparo_separador_faltando`: 93

**XML** — ocorrências de leitura:

- `bloco_incompleto_descartado`: 3
- `encoding_declarado_divergente`: 5
- `encoding_utf-8`: 100
- `reparo_amp_sem_escape`: 422
- `reparo_tag_sem_fechamento_CC`: 3
- `reparo_tag_sem_fechamento_Fav`: 1
- `reparo_tag_sem_fechamento_tipo`: 1
- `reparo_tag_sem_fechamento_valor`: 1

### Marcas de qualidade

Um registro pode ter várias marcas. As marcas em **negrito** tornam o pagamento não confiável (`confiavel = False`): ele nunca pode ser enviado.

| Marca | Registros lidos | Pagamentos (após dedupe) | Significado |
|---|---:|---:|---|
| cc_ausente | 1.605 | 1.588 | centro de custo vazio (a política manda usar o CC padrão do fornecedor) |
| **cc_invalido** | 1.479 | 1.463 | centro de custo que não existe no cadastro (ex.: CC-FIN-97) |
| fornecedor_fora_cadastro | 1.265 | 1.252 | CNPJ válido que não está na aba fornecedores |
| **data_ausente** | 1.204 | 1.190 | data vazia |
| **valor_ausente** | 1.146 | 1.137 | valor vazio |
| **data_invalida** | 1.042 | 1.033 | data impossível (mês 13, 31/04, mês 'xxx') ou fora de 2026 |
| **sem_protocolo** | 950 | 950 | registro sem protocolo |
| **valor_negativo** | 454 | 450 | valor negativo |
| xml_reparado | 428 | 418 | bloco XML reparado (& sem escape ou tag sem fechamento) |
| **valor_zero** | 323 | 321 | valor igual a zero |
| linha_reparada | 161 | 159 | linha TXT com separador faltando ou duplicado, reparada |
| **valor_suspeito_x100** | 102 | 102 | acima de R$ 1 milhão fora a folha (vírgula decimal perdida?) |
| via_ausente | 64 | 64 | via não informada (assumida 1ª via) |
| **linha_truncada** | 64 | 64 | linha de largura fixa cortada antes dos 103 caracteres |
| forma_ausente | 64 | 64 | forma de pagamento vazia |
| **cnpj_invalido** | 36 | 35 | CNPJ malformado e sem como corrigir com evidência |
| **cnpj_ausente** | 28 | 28 | CNPJ vazio e sem como recuperar pelo nome |

### Correções feitas (só com evidência)

Cada correção fica registrada na coluna `correcoes` do próprio registro, com o valor original e o motivo. O valor bruto continua em `campos_brutos`.

| Correção | Quantidade | Evidência |
|---|---:|---|
| cnpj_pelo_nome_cnpj_ausente | 1.689 | CNPJ vazio preenchido: nome bate exatamente com um único fornecedor do cadastro |
| cc_formato | 1.489 | CC fora do padrão (CCMKT01, MKT-03, minúsculas) padronizado; só se o resultado existe no cadastro |
| cnpj_pelo_nome_cnpj_invalido | 757 | CNPJ malformado corrigido: nome bate exatamente com um único fornecedor do cadastro |
| cnpj_letra_o | 626 | CNPJ com letra O no lugar de 0; trocado só porque o resultado existe no cadastro |
| conta_destino_preenchido_por_copia | 99 | campo vazio na cópia principal, preenchido com o de outra cópia do protocolo |
| codigo_barras_preenchido_por_copia | 17 | campo vazio na cópia principal, preenchido com o de outra cópia do protocolo |

Não corrigido de propósito: datas impossíveis, valores negativos/zero, CC inexistente e valores x100 sem outra cópia que confirme. Ficam marcados.

### Duplicatas por protocolo

| Tipo | Protocolos | Quem prevalece |
|---|---:|---|
| par de vias (1ª + 2ª) | 500 | a 2ª via, e o `arquivo` apontado é o dela |
| cópia em outro arquivo | 902 | a com menos marcas impeditivas; empate pela ordem de arquivo/linha |
| cópia no mesmo arquivo | 439 | idem |

Cópias da mesma via que discordam em data, valor, CNPJ ou CC: o pagamento recebe `conflito_entre_copias`, fica não confiável e a política escala. 1ª e 2ª via diferentes não é conflito: vale a 2ª via, e a diferença fica anotada em `observacoes`.

**Conflitos entre cópias: 0.**

### Rodapés TOTAL

TXT trazem quantidade e soma (o layout fixo, só a quantidade); Excel traz só a soma, por aba. XML não tem rodapé.

| Arquivo | Aba | Qtd. declarada | Qtd. lida | Soma declarada | Soma lida | Diferença | Bate |
|---|---|---:|---:|---:|---:|---:|:---:|
| CNAB_0207.txt |  | 1.000 | 1000 | 8.687.295,26 | 8.687.295,26 | 0,00 | sim |
| CNAB_2001.txt |  | 1.000 | 1000 | — | 7.160.448,62 | — | sim |
| Controle de pagamentos v10.xlsx | Abr-26 | — | 1000 | 11.799.555,62 | 11.799.555,62 | 0,00 | sim |
| Controle de pagamentos v10.xlsx | Abr-26' | — | 1000 | 8.740.476,34 | 8.740.476,34 | 0,00 | sim |
| Controle de pagamentos v16.xlsx | Jul-26 | — | 2000 | 17.519.830,52 | 17.519.830,52 | 0,00 | sim |
| Controle de pagamentos v19.xlsx | Ago-26 | — | 2000 | 20.247.209,05 | 20.247.209,05 | 0,00 | sim |
| Controle de pagamentos v4.xlsx | Fev-26 | — | 1001 | 11.027.780,29 | 11.027.780,29 | 0,00 | sim |
| Controle de pagamentos v4.xlsx | Fev-26' | — | 1000 | 9.266.789,85 | 9.266.789,85 | 0,00 | sim |
| Pagamentos 02-2026 (cópia).xlsx | Fev-26 | — | 667 | 4.867.693,19 | 4.867.693,19 | 0,00 | sim |
| Pagamentos 02-2026 (cópia).xlsx | Fev-26' | — | 667 | 5.108.944,10 | 5.108.944,10 | 0,00 | sim |
| Pagamentos 02-2026 (cópia).xlsx | Fev-26'' | — | 667 | 4.949.904,92 | 4.949.904,92 | 0,00 | sim |
| Pagamentos 03-2026 (cópia).xlsx | Mar-26 | — | 667 | 6.074.030,95 | 6.074.030,95 | 0,00 | sim |
| Pagamentos 03-2026 (cópia).xlsx | Mar-26' | — | 667 | 5.463.148,16 | 5.463.148,16 | 0,00 | sim |
| Pagamentos 03-2026 (cópia).xlsx | Mar-26'' | — | 667 | 10.647.561,30 | 10.647.561,30 | 0,00 | sim |
| Pagamentos 04-2026 (cópia).xlsx | Abr-26 | — | 2000 | 16.523.843,56 | 16.523.843,56 | 0,00 | sim |
| Pagamentos 06-2026 (cópia).xlsx | Jun-26 | — | 2000 | 15.691.423,79 | 15.691.423,79 | 0,00 | sim |
| Pagamentos 06-2026 (cópia)_2.xlsx | Jun-26 | — | 2000 | 22.886.089,71 | 22.886.089,71 | 0,00 | sim |
| Pagamentos 09-2026 (cópia).xlsx | Set-26 | — | 1000 | 13.859.428,86 | 13.859.428,86 | 0,00 | sim |
| Pagamentos 09-2026 (cópia).xlsx | Set-26' | — | 1000 | 11.239.527,87 | 11.239.527,87 | 0,00 | sim |
| Pagamentos_mai_11.xlsx | Mai-26 | — | 667 | 5.063.533,52 | 5.063.533,52 | 0,00 | sim |
| Pagamentos_mai_11.xlsx | Mai-26' | — | 667 | 5.426.573,40 | 5.426.573,40 | 0,00 | sim |
| Pagamentos_mai_11.xlsx | Mai-26'' | — | 666 | 6.992.444,24 | 6.992.444,24 | 0,00 | sim |
| Pagamentos_mai_13.xlsx | Mai-26 | — | 2000 | 16.459.894,96 | 16.459.894,96 | 0,00 | sim |
| conciliacao_02.xlsx | Jan-26 | — | 2001 | 19.219.015,62 | 19.219.015,62 | 0,00 | sim |
| conciliacao_07.xlsx | Mar-26 | — | 667 | 5.140.570,71 | 5.140.570,71 | 0,00 | sim |
| conciliacao_07.xlsx | Mar-26' | — | 667 | 6.554.340,60 | 6.554.340,60 | 0,00 | sim |
| conciliacao_07.xlsx | Mar-26'' | — | 667 | 5.042.586,00 | 5.042.586,00 | 0,00 | sim |
| conciliacao_22.xlsx | Set-26 | — | 1000 | 9.032.287,44 | 9.032.287,44 | 0,00 | sim |
| conciliacao_22.xlsx | Set-26' | — | 1000 | 8.997.970,98 | 8.997.970,98 | 0,00 | sim |
| conciliacao_25.xlsx | Out-26 | — | 2000 | 23.099.786,13 | 23.099.786,13 | 0,00 | sim |
| extrato_202603_12.txt |  | 1.000 | 1000 | 10.944.561,72 | 10.944.561,72 | 0,00 | sim |
| extrato_202605_22.txt |  | 1.000 | 1000 | — | 9.171.885,98 | — | sim |
| extrato_202606_26.txt |  | 1.000 | 1000 | 7.610.109,88 | 7.610.109,88 | 0,00 | sim |
| extrato_202610_50.txt |  | 999 | 999 | 11.601.384,22 | 11.601.384,22 | 0,00 | sim |
| pagamentos_008.txt |  | 1.000 | 1000 | 8.509.998,63 | 8.509.998,63 | 0,00 | sim |
| pagamentos_009.txt |  | 1.000 | 1000 | 9.095.146,74 | 9.095.146,74 | 0,00 | sim |
| pagamentos_015.txt |  | 1.000 | 1000 | — | 10.723.274,92 | — | sim |
| pagamentos_020.txt |  | 1.000 | 1000 | 8.701.607,91 | 8.701.607,91 | 0,00 | sim |
| pagamentos_046.txt |  | 1.000 | 1000 | — | 10.169.044,44 | — | sim |
| relatorio_tesouraria_17.xlsx | Jul-26 | — | 1000 | 8.008.025,41 | 8.008.025,41 | 0,00 | sim |
| relatorio_tesouraria_17.xlsx | Jul-26' | — | 1000 | 9.368.475,34 | 9.368.475,34 | 0,00 | sim |
| relatorio_tesouraria_8.xlsx | Abr-26 | — | 1000 | 7.779.046,13 | 7.779.046,13 | 0,00 | sim |
| relatorio_tesouraria_8.xlsx | Mar-26 | — | 1001 | 10.723.999,31 | 10.723.999,31 | 0,00 | sim |
| saida_banco_2.txt |  | 1.000 | 1000 | 8.606.490,63 | 8.606.490,63 | 0,00 | sim |
| saida_banco_29.txt |  | 1.000 | 1000 | 9.381.736,77 | 9.381.736,77 | 0,00 | sim |
| saida_banco_33.txt |  | 1.000 | 1000 | 14.331.378,06 | 14.331.378,06 | 0,00 | sim |
| saida_banco_41.txt |  | 1.000 | 1000 | 8.801.085,34 | 8.801.085,34 | 0,00 | sim |
| saida_banco_49.txt |  | 1.000 | 1000 | 9.609.630,74 | 9.609.630,74 | 0,00 | sim |
