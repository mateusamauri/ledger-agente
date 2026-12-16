# Arquitetura do Ledger

Para cada pedido de comprovante, o Ledger decide `enviar`, `pedir_informacao` ou `escalar`. **A IA entende e decide; as ferramentas garantem as regras; uma trava em código bloqueia qualquer envio indevido; o humano só recebe o que a política manda escalar.**

```mermaid
flowchart LR
    subgraph Entrada
        A[Comprovantes<br/>XML · TXT · XLSX]
        B[Cadastro<br/>centros_de_custo.xlsx]
        P[Pedidos<br/>CSV · Slack · e-mail]
    end
    subgraph Dados
        C[tratamento/ingestao/ + atualizacao.py<br/>leitura tolerante, cache por hash]
        D[tratamento/base.py<br/>padroniza, deduplica, marca qualidade]
        E[(pagamentos.parquet<br/>+ versao.json)]
    end
    subgraph Decisão
        F[agente/ferramentas.py<br/>busca, permissão, CC<br/>código determinístico]
        G[agente/agente.py<br/>Claude Haiku com tool use]
        R[politica.decidir_por_regras<br/>mesmo núcleo, sem IA]
        T{politica.trava_final}
    end
    subgraph Saídas
        S1[predicoes.csv]
        S2[rastros.jsonl · execucoes.jsonl]
        S3[fila_humana.csv · divergencias.csv]
    end
    API[api.py · FastAPI] --> G
    API --> R
    CHAT[Página do chat] --> API
    A --> C --> D --> E --> F
    B --> D
    B --> F
    P --> G
    P --> R
    G <--> F
    R --> F
    G --> T
    R --> T
    T --> S1
    T --> S2
    T --> S3
```

## Componentes

| Componente | Por que existe |
|---|---|
| `tratamento/ingestao/` (leitores XML, TXT, Excel) | Os arquivos são sujos demais para leitores prontos: encoding errado, `&` sem escape, separador faltando, cabeçalho em linha variável. Cada problema vira contagem, nunca exceção. |
| `tratamento/atualizacao.py` + `base.py` | Base canônica única (149.997 registros): padroniza, deduplica (a 2ª via prevalece), marca o que não é confiável e só publica se os invariantes passarem. Lê só arquivos novos (cache por hash). |
| `agente/ferramentas.py` | Fatos que o modelo não pode inventar: quem é o solicitante (cadastro), qual fornecedor, quais pagamentos, quem pode receber. Código determinístico. |
| `agente/agente.py` + `llm/` | O modelo (Claude Haiku) lê o pedido em linguagem livre, chama as ferramentas, interpreta critérios ("o mais antigo") e decide. Laço de tool use curto, sem framework. |
| `agente/politica.py` (regras + `trava_final`) | Decisor sem IA, de referência, e a trava que revê todo `enviar`: permissão relida do cadastro, registro confiável, escolha verificável. Vale para regras e agente. |
| `agente/resposta.py` | Os textos ao solicitante são do código: até 5 linhas, conta só com 4 dígitos, nunca código de barras, e nada que revele o que a busca achou. |
| `api.py` + `chat.py` + `static/` (chat) | A porta de entrada para pedir na hora, com identidade de login e a mesma decisão do lote. A visão interna ("Como decidi") só para Finanças. |
| `scripts/` (lote, avaliação, auditoria) | `rodar_agente.py` gera o `predicoes.csv` (retomável); `avaliar.py` mede no simulado; `auditar_predicoes.py` reconfere 100% dos envios sem usar o código do agente. |

## Alternativas descartadas

| Alternativa | Por quê |
|---|---|
| Fluxo fixo só com regras | Empata no treino (200/200), mas acerta 33 de 60 pedidos em linguagem livre; o agente acerta 59. As regras ficaram como referência e como motor sem IA do chat. |
| .NET | O ecossistema de dados (DuckDB, openpyxl, rapidfuzz) e o SDK oficial são mais diretos em Python. |
| Framework de agentes (LangChain etc.) | O laço tem poucas dezenas de linhas com o SDK oficial; um framework esconderia onde entra a trava. |
| Streamlit | Juntaria tela e servidor; a API separa identidade e sigilo da tela e serve a outros canais. |
| Sonnet nos 7.800 | Cerca de 18 vezes mais caro, sem erro restante que um modelo maior corrigisse. |
| Ensinar frase por frase | Cada frase virava regra nova; trocamos por ferramentas gerais (ordenação) e verificação em código. |

## Pontos de intervenção humana

| Ponto | Quando |
|---|---|
| Escalar | a política manda: folha fora de RH/Finanças, outra área, nada encontrado, registro não confiável, nome duvidoso, trava ou falha do agente |
| Fila humana (`saida/fila_humana.csv`) | todo escalado do chat, com motivo e rastro |
| Divergências (`saida/divergencias.csv`) | agente e regras discordam no lote; alerta de deriva se a proporção mudar mais de 10 pontos |
| Revisão por amostragem | uma amostra dos envios por semana (proposta), além da auditoria de 100% dos envios |
| Visão do financeiro | quem é de Finanças vê o "Como decidi" de cada resposta do chat |

## Escolha do modelo

Usamos o Haiku, o modelo mais barato da Anthropic, que acertou 200/200 no treino e 59/60 nos reescritos.
