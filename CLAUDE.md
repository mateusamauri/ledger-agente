# CLAUDE.md — Agente de comprovantes (case Next AI · Grupo OLX)

Este arquivo dá contexto ao Claude Code. Leia inteiro antes de qualquer tarefa.

## O que estamos construindo
Um **agente com ferramentas** que, para cada pedido de comprovante de pagamento, decide uma de três ações:
`enviar`, `pedir_informacao` ou `escalar`.

- **Pedidos:** 8.000 no total (CSV 3.000, Slack JSON 3.000, e-mails .eml 2.000). 200 têm gabarito em `treino/respostas_treino.csv`; precisamos prever os outros **7.800**.
- **Comprovantes:** cerca de 150.000 registros espalhados em 175 arquivos (XML 100, TXT 50, XLSX 25), com layouts descritos em `dicionario_layouts.md`.
- **Regras:** estão em `politica_atendimento.md`. Releia sempre que mexer na lógica de decisão.

Princípio central: **a IA entende e decide; as ferramentas garantem as regras; o humano só recebe o que a política manda escalar.**
- O modelo de linguagem lê o pedido, chama as ferramentas e escolhe a ação.
- As ferramentas são código determinístico: busca na base, permissão, centro de custo.
- Uma **trava final em código** bloqueia qualquer `enviar` que não passe na checagem de permissão ou que use registro marcado como não confiável. Enviar comprovante a quem não pode receber é o erro mais grave do case. Na dúvida, nunca enviar.

## Regras inegociáveis do repositório
- **Nunca** commitar a base (`base_candidato/` ou `base_candidato.zip`), chaves de API, tokens ou dados pessoais. A base fica em `data/base_candidato/`, que está no `.gitignore`. O README diz onde colocá-la.
- A chave de API fica em `.env` (também no `.gitignore`); o repositório traz só um `.env.example`.
- Prazo: commits depois de **16/12/2026 às 14h** são ignorados pela banca.
- Todo trecho relevante feito com ajuda de IA entra em `docs/log_uso_ia.md`: o que foi pedido, o que saiu certo e o que precisou ser corrigido. Isso é um entregável avaliado; atualize a cada sessão.

## Stack (decidida)
| Camada | Escolha | Motivo |
|---|---|---|
| Linguagem | Python 3.11+ | Melhor ecossistema para dados e IA |
| Ambiente | `uv` (com `pyproject.toml`) | Instalação rápida e reprodutível |
| Leitura | openpyxl, xml.etree com reparo de bloco, leitura de TXT própria | Os arquivos são sujos demais para leitores prontos |
| Base tratada | DuckDB (arquivo local em `data/processado/`) | SQL rápido em 150 mil linhas, sem servidor |
| Nomes aproximados | rapidfuzz | Rápido e explicável |
| Modelo | Claude Haiku nos 7.800; Sonnet só na comparação dos 200 de treino | Custo baixo; a comparação vira argumento na banca |
| Agente | SDK oficial `anthropic` com tool use nativo, **sem framework** | Código curto que eu consigo explicar linha a linha |
| Adaptador de modelo | `MODELO=claude-haiku-...` ou `MODELO=ollama:qwen2.5` | Permite rodar local quando o dado não pode sair da empresa |
| Interface | Linha de comando (+ demo opcional em Streamlit, só no fim e se der tempo) | Os entregáveis vêm primeiro |
| Qualidade | pytest + ruff | Testes são entregável |

Antes de usar qualquer SDK, confira na documentação oficial o nome atual dos modelos e a forma de chamada; não confie em versões de memória.

## Estrutura sugerida
```
src/agente_comprovantes/
  ingestao/        # leitores xml.py, txt.py, excel.py (tolerantes a erro)
  normalizacao.py  # datas, valores, forma, CNPJ, CC, nomes, vias
  base.py          # gera a base canônica + marcas de qualidade + dedupe
  pedidos.py       # lê CSV/Slack/e-mail e extrai fornecedor, data, valor...
  ferramentas.py   # as funções que o agente pode chamar
  politica.py      # regras da política em código + trava final
  resposta.py      # rascunho de resposta + validador (≤5 linhas, conta 4 dígitos, sem código de barras)
  llm/             # adaptadores: anthropic.py, ollama.py
  agente.py        # laço de tool use
scripts/           # construir_base.py, rodar_agente.py, avaliar.py
tests/
docs/              # arquitetura.md, qualidade_dados.md, log_uso_ia.md, custo.md
saida/predicoes.csv
```

## Fatos da base (já levantados; use como critério de aceitação)
**Leitura**
- **XML:**
  - Há 2 layouts (v1 `<pagamento>`, v2 `<Registro>`).
  - 5 arquivos declaram ISO-8859-1, mas o conteúdo é UTF-8: decodificar pelos bytes, não pela declaração.
  - 10 arquivos estão malformados: 422 blocos com `&` sem escape e 6 tags sem fechamento (`valor`, `tipo`, `Fav`, `CC`). É preciso reparar bloco a bloco.
  - A 2ª via fica em `segundaVia@emitidoEm` (v1) e em `via="2"` / `emitido` (v2).
  - 3 arquivos terminam no meio do último registro (`pagamentos_jul_71`, `remessa_0705_1105`, `remessa_2403_2703`), o que faz 3 registros se perderem.
- **TXT** (3 layouts: `;` com cabeçalho, `|` sem cabeçalho, largura fixa de 103):
  - cabeçalho repetido no meio do `pagamentos_032.txt`;
  - 98 linhas vazias;
  - cerca de 92 linhas com separador faltando (data+valor, valor+nome ou nome+CNPJ grudados);
  - 68 linhas com `||` duplicado;
  - 64 linhas de largura fixa truncadas (manter o que der e marcar);
  - valores negativos no layout fixo;
  - 8 arquivos em cp1252;
  - rodapés `TOTAL;qtd;soma`, `TOTAL|qtd|soma` e `99999999TOTAL 000001000`.
- **Excel:**
  - o cabeçalho fica entre a linha 1 e a 5, com 27 nomes de coluna diferentes e ordem variável (ID, Dt. Pagamento, Valor (R$), C. Custo, Dados bancários, Emissão...);
  - abas com nomes como "Abr-26" e "Abr-26'" têm dados **diferentes**: ler todas;
  - a aba oculta `aux` é só um mapa de forma de pagamento, sem pagamentos;
  - linha TOTAL com posição variável e linhas vazias.
- **Rodapés:** 48 no total, e a contagem e a soma lidas batem em **todos os 48** (em `extrato_202606_26.txt` a soma bate ao centavo, 7.610.109,88; os 7 registros sem valor também ficaram fora da soma declarada).
- **Meta de leitura:** 149.997 registros.

**Conteúdo**
- **Protocolos:** 147.206 únicos, numerados de 1 a 148.150; 950 registros não têm protocolo (149.997 − 950 − 1.841 = 147.206).
- **Duplicatas:** 1.841 protocolos aparecem 2 vezes:
  - 902 idênticos em arquivos diferentes;
  - 439 idênticos no mesmo arquivo;
  - 500 pares de 1ª e 2ª via (prevalece a 2ª; o gabarito sempre aponta o **arquivo da 2ª via**).
- **Campos sujos:**
  - CNPJ: vazio, com letra O no lugar de 0, ou com dígito faltando;
  - datas impossíveis (mês 13, 31/04, ano 0202/2016/2062/2610, mês "xxx");
  - valores vazios, negativos ou zero;
  - cerca de 100 valores acima de R$ 1 milhão fora a folha, por vírgula decimal perdida (por exemplo "1.320.817,00" = 13.208,17);
  - CC realmente vazio (1.605), em formato curto e padronizável (526 sem hífen, como `CCMKT01`, e 463 sem prefixo, como `MKT-03`) ou inexistente no cadastro (1.479, como `CC-FIN-97`);
  - nomes com erro de digitação, truncados em 40 caracteres (layout fixo), com espaços duplos ou mojibake;
  - 12 grafias para PIX, TED e boleto.
- **Fornecedores fora do cadastro:** 18 CNPJs (99.300.000 a 99.300.017) aparecem em 1.265 pagamentos, mas não estão em `fornecedores`.
- **Fornecedores "especiais":** 23 CNPJs 99.1xx.2xx, com 141 pagamentos de julho a outubro (Saúde Ativa, NuvemBR, SegCiber...).
- **Folha:** CNPJ 99.122.222, CC-RH-02. São só **4 pagamentos**: 05/07, 05/08, 05/09 e 05/10, entre R$ 1,2 e 1,6 milhão.

**Pedidos**
- Os solicitantes estão 100% no cadastro e a área da assinatura do e-mail confere. A área sempre vem do **cadastro**.
- Cerca de 17 modelos de frase. Casos a cobrir:
  - cerca de 300 citam fornecedores que **não existem** (Ondas, Coral, Zênite, Jangada, Oásis, Tufão...), o que leva a escalar;
  - cerca de 465 trazem erro de digitação (Busola, Mosico, Pama...). A comparação aproximada precisa barrar falso positivo como "Coral Engenharia" virando "Alvorada Engenharia";
  - nomes curtos de fornecedores especiais ("NuvemBR", "Dados & Co");
  - 500 de folha (julho a outubro);
  - 100 com "que saiu ontem" (os pedidos são de novembro e não há pagamento em novembro), o que leva a escalar;
  - 551 com data ISO no texto;
  - 500 com valor aproximado ("cerca de R$ 8,2 mil").

## Decisões de política (ambiguidades resolvidas por nós; documentar no README)
| Situação | Ação |
|---|---|
| Folha pedida por área fora de RH e Finanças | escalar (regra 1, antes de tudo) |
| Nenhum candidato, fornecedor inexistente, "saiu ontem" | escalar (regra 5) |
| Vários pagamentos diferentes, com ≥1 candidato da área do solicitante | pedir_informacao (regra 3/6) |
| Vários pagamentos diferentes, todos de outra área | escalar |
| Um pagamento, área dona do CC = área do solicitante | enviar |
| Um pagamento, outra área | escalar (regra 2) |
| Registro sem CC → usar o CC padrão do fornecedor; fornecedor fora do cadastro e sem CC | escalar |
| Registro sem protocolo, com CC inválido ou com marca de não confiável | escalar |
| Diferença de valor só por erro x100 comprovado por outra cópia | tratar como o mesmo valor |

Toda decisão precisa ser validada nos 200 pedidos de treino. Se o gabarito discordar, pare e me avise; não ajuste a regra em silêncio.

## Formato de saída
`saida/predicoes.csv` com as colunas `id_pedido, acao, protocolo, arquivo, justificativa, resposta_rascunho`.
- Para `enviar`: o protocolo e o arquivo (o da 2ª via, se existir).
- Para os demais: esses campos podem ficar vazios.
- A resposta segue a política: até 5 linhas, cordial, em português.
  - Se enviar: citar fornecedor, data e valor; conta só com os 4 últimos dígitos; nunca o código de barras.
  - Se pedir informação: dizer exatamente o que falta.
  - Se escalar: dizer que o financeiro vai retornar.

## Como trabalhar comigo
- Trabalhe **uma fase por vez** e pare ao fim de cada uma para eu revisar.
- Escreva testes junto com o código. Antes de declarar algo pronto, rode `pytest` e os scripts.
- Prefira código simples e legível a abstrações; eu preciso explicar cada parte na banca.
- Comentários e documentação em português.
