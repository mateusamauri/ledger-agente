# Arquitetura do Ledger

Ledger é o nome do agente de comprovantes (o pacote Python continua `agente_comprovantes`).

**Princípio:** a IA entende e decide; as ferramentas garantem as regras; o humano só recebe o que a política manda escalar.

```
pasta de entrada (XML/TXT/XLSX)          cadastro (centros_de_custo.xlsx)
        │                                          │
        ▼                                          │
 atualizacao.py ── manifesto + cache por sha256 ───┤
   (lê só o novo)   data/processado/lidos/         │
        │                                          │
        ▼                                          ▼
 base.py: padroniza, deduplica, marca  ──►  invariantes ──► publica (troca atômica) + versao.json
        │                                     │ falhou
        ▼                                     └──► _bloqueada/ (a base anterior continua)
 pagamentos.parquet / registros.parquet / manifesto.parquet / qualidade_dados.md
        │
        ▼
 ferramentas.py (DuckDB em memória; confere versao.json a cada pedido e recarrega se mudou)
        │
        ▼
 agente.py (Claude, tool use)  ou  politica.decidir_por_regras
        │
        ▼
 politica.trava_final ──► predicoes.csv, rastros.jsonl, divergencias.csv, execucoes.jsonl
```

## Camadas

1. **Leitura (`ingestao/`).** Há um leitor por formato, tolerante a erro. Cada problema vira uma contagem, nunca uma exceção.
2. **Atualização (`atualizacao.py`).**
   - O manifesto tem uma linha por arquivo: caminho, sha256, tamanho, formato, registros, problemas, situação (ok, parcial, quarentena, duplicado) e data de leitura.
   - Os registros brutos ficam em cache por hash. A chave do cache inclui um hash do código dos leitores, então mudar um leitor força a releitura.
   - A quarentena recebe:
     - extensão desconhecida;
     - arquivo ilegível;
     - arquivo sem nenhum registro;
     - arquivo sem nenhum protocolo válido.

     Um arquivo XML cortado no meio é *parcial*: entra na base e a perda é contada.
   - Um arquivo idêntico com outro nome é *duplicado*. O canônico é o primeiro na ordem dos caminhos.
3. **Base (`base.py`).** Sempre sobre todos os registros:
   - padronização;
   - deduplicação: a 2ª via prevalece, e cópias idênticas se fundem;
   - `conflito_entre_copias` quando cópias da **mesma via** discordam em valor, data, CNPJ ou CC. A marca deixa o pagamento não confiável, e a política escala;
   - marcas de qualidade.
4. **Invariantes e versão.** Os quatro invariantes bloqueiam a publicação. `versao_base` é um hash dos hashes do manifesto e do cadastro, então um cadastro novo também gera uma versão nova. `versao.json` traz `atualizada_em` e `pagamentos_ate`, e o agente recebe os dois.
5. **Ferramentas e política.** Código determinístico:
   - busca, permissão pelo cadastro **atual**, centro de custo;
   - a trava final, que bloqueia qualquer `enviar` sem permissão ou de pagamento não confiável.

   Quando a data pedida está perto ou depois de `pagamentos_ate` (folga de 3 dias), a resposta de escalar avisa que o pagamento pode ainda não ter chegado. O aviso depende só da data pedida: aparece achando ou não o pagamento (ver "Sigilo da resposta").
6. **Agente (`agente.py`, `llm/`).** Laço de tool use com o SDK oficial, ou com o Ollama para rodar localmente. As travas são as mesmas do decisor por regras.
7. **Operação.**
   - `rodar_agente.py` é retomável: pula os pedidos já decididos e, com `--reprocessar-versao-antiga`, refaz os decididos com uma base antiga;
   - `execucoes.jsonl` registra a deriva de cada execução.

   Ver `docs/operacao.md`.

## Sigilo da resposta ao solicitante

**Regra:** o texto ao solicitante só pode depender do pedido e de regras públicas, nunca do resultado da busca nos pagamentos. Se dependesse, a diferença entre duas respostas revelaria se um pagamento existe. Por exemplo, "é de outra área" contra "não encontrado" confirmaria a quem não tem permissão que aquele pagamento existe.

Essa falha foi apontada na revisão. Antes, a resposta de escalar e o "Como decidi" do chat deixavam a busca vazar.

| Situação | Texto ao solicitante |
|---|---|
| Folha pedida fora de RH/Finanças | motivo explicado (regra 1 é pública) |
| "Saiu ontem" sem data | motivo explicado, com o aviso de atraso se couber |
| Fornecedor sem nada parecido **no cadastro** | motivo explicado |
| Limite de 3 voltas no chat | motivo explicado |
| Nenhum pagamento, outra área, não confiável, conflito entre cópias, trava final, falha do agente, nome na zona cinzenta | **um texto único**: "Seu pedido precisa de uma conferência do financeiro, que vai retornar em breve." |

Como a regra é garantida:
- **Motivo decidido antes da busca.** `politica.motivo_publico` usa só os campos lidos do texto do pedido, a área do cadastro e o cadastro de fornecedores. O fornecedor é procurado com `so_cadastro=True`, que ignora os nomes que só aparecem nos pagamentos. Sem isso, um fornecedor fora do cadastro com pagamentos receberia um texto diferente de um fornecedor inventado. O motivo "fornecedor" só vale quando o cadastro não tem nada parecido: na zona cinzenta, o agente pode ter achado o fornecedor e o texto seria falso.
- **Aviso de atraso pela data pedida.** Ele depende só da data ou do mês pedido contra `pagamentos_ate`, que é público e aparece no rodapé do chat. O aviso acompanha o texto único e o motivo "ontem"; com os outros motivos ele só confundiria.
- **Um gerador para todo escalar.** `politica.resposta_de_escalar` atende regras, IA, trava, falha e o limite do chat. No agente, o texto de escalar do modelo é **sempre** descartado e fica só no rastro, porque um texto livre depende do que o modelo viu.
- **`pedir_informacao` não diz quantos pagamentos existem.** A contagem incluiria os que a pessoa não pode ver; a alternativa de contar só os permitidos ficaria estranha quando há 1 permitido e outros não, e o texto diria "1 pagamento" e ainda perguntaria qual.
- **Validador.** `resposta.validar_sem_detalhes` barra protocolo, valor, data (exceto a de `pagamentos_ate`), centro de custo e contagem de pagamentos no texto de pedir e de escalar. O prompt do agente tem os mesmos limites.
- **No chat, o "Como decidi" é visão interna.** Ele só sai da API se o servidor for iniciado com `LEDGER_VISAO_FINANCEIRO=1`: quem decide é quem inicia o servidor, não quem usa o chat. Sem a variável, a API não devolve o "Como decidi", a justificativa interna, o arquivo de origem nem o motor usado, e a página não mostra o interruptor nem o seletor de motor. Há teste que confere que nenhuma resposta da API traz protocolo, valor ou CC do pagamento de outra área. Com a variável, a página ainda começa com o interruptor desligado.
  - **Em produção,** essa visão viria do perfil no login (SSO), concedida só ao time financeiro.
  - **Na demo,** a variável faz esse papel.

**Limite que continua, por decisão de política:** a **ação** ainda pode revelar algo. Um pedido com 1 pagamento da área e 1 de outra área recebe `pedir_informacao`, enquanto só o da área receberia `enviar`. Isso vem da regra 3 ("vários pagamentos diferentes → perguntar") e não foi alterado.

A justificativa interna, a fila humana e os rastros continuam detalhados.

## Modo conversa (chat) e a API como porta de entrada

```
página do chat        portal interno        bot do Slack       ← clientes (só a página existe hoje)
 (static/, JS puro)          │                    │
        └────────────────────┼────────────────────┘
                             ▼  HTTP + sessão
api.py (FastAPI): sessão e identidade no servidor, o que cada perfil vê, proteções da web
        │
        ▼
chat.py: identidade do login, voltas, registro, o que vai à tela
        │  mesmo pedido, mesmo formato do lote
        ▼
politica.decidir_por_regras  ou  agente.decidir_com_agente  ──► politica.trava_final
        │
        ▼
rastros_chat.jsonl (toda decisão)    fila_humana.csv (escalados, com motivo e rastro)
```

- **A API é a porta de entrada.** Todo canal novo chama a mesma API e herda a mesma decisão, a mesma trava, o mesmo sigilo e o mesmo registro. Um portal interno ou um bot de Slack não precisariam de regra própria: só traduziriam a mensagem e a identidade do canal para a API. A API não tem regra de política: ela cuida da sessão, de quem é a pessoa e do que cada perfil pode ver.
- **Motor do servidor.** Quem pede não escolhe o motor: vale `LEDGER_MOTOR` (padrão `regras`). Se ele estiver indisponível (sem chave, Ollama fora do ar, cliente que não inicia), a API usa o de regras e registra o motivo no log do servidor, sem mostrar nada técnico na tela. O campo `motor` do navegador só é aceito na visão do financeiro (há teste dos dois casos).
- **Mesmo núcleo.** O chat monta o pedido no mesmo formato do lote e chama a mesma função de decisão. A trava final é a mesma, e não há regra de política nova. A única regra própria da conversa é o limite de voltas: no máximo 3 decisões por pedido; se a 3ª ainda for `pedir_informacao`, o pedido é escalado.
- **Voltas.** A resposta da pessoa entra como "Complemento: …" depois do pedido original. As duas partes são decididas juntas, como um pedido só, sem memória escondida entre as voltas.
- **"Como decidi".** É a visão interna do financeiro: só com `LEDGER_VISAO_FINANCEIRO=1` no servidor, e desligada por padrão (ver "Sigilo da resposta"). Vem do rastro, e cada motor o preenche de um jeito:
  - **agente:** o rastro é o próprio laço de tool use;
  - **regras:** um gravador embrulha as ferramentas e anota cada chamada no mesmo formato. Ele só observa e não muda nenhum resultado. A 2ª consulta ao solicitante aparece como "(trava final)", porque é a trava relendo o cadastro.
- **Base sempre em dia.** Cada volta chama `conferir_versao()`, como o lote. O rodapé lê o `versao.json`.

### Identidade: ganho de segurança em relação ao e-mail e ao Slack
Nos canais do case, a identidade sai de quem enviou a mensagem: o remetente do e-mail ou o usuário do Slack. Isso depende de o canal não ser forjado, e a assinatura do e-mail ainda traz uma área escrita à mão. No chat:
- quem pede é quem **fez login** (SSO na produção; na demo, `POST /api/entrar` com uma pessoa da lista do cadastro);
- a sessão é um cookie com um identificador aleatório (HttpOnly, SameSite=Strict). Quem entrou e as conversas ficam no servidor; o navegador nunca diz quem é. Um campo `email` ou `area` no corpo da requisição é ignorado (há teste: Bia mandando `area: "Tech"` continua sendo Bia, de Marketing);
- uma conversa só pode ser continuada pela sessão que a abriu; a de outra sessão responde "não encontrada";
- só o e-mail do login vai para o pedido;
- nome e área são procurados no cadastro **vigente** a cada volta. Texto como "sou da área de Tech" não muda nada (há teste para isso);
- se a pessoa sair do cadastro com o chat aberto, a próxima decisão já a trata como fora do cadastro e escala.

### Segurança da página e da API
- O texto do usuário é dado, não instrução. Isso já está no prompt de sistema, e o pedido vai entre `<pedido>…</pedido>`.
- Todo texto entra na página por `textContent`, nunca como HTML: um pedido com `<script>` aparece como texto. Um teste confere que o JavaScript não usa nenhuma API que interpreta HTML.
- A CSP (`Content-Security-Policy`) só aceita arquivos da própria origem e nenhum script inline. Se algum HTML escapasse, ele não rodaria.
- Sem CORS: a API não manda `Access-Control-Allow-Origin`, então outro site não lê as respostas com a sessão de quem está logado. O cookie `SameSite=Strict` impede que outro site o envie.
- Cada mensagem tem no máximo 1.000 caracteres, conferidos na API (e no núcleo), não só na página.
- Nenhuma conta completa ou código de barras chega à tela:
  - o cartão mostra só o final da conta;
  - o "Como decidi" usa o mesmo resumo de pagamento que o modelo vê, sem conta nem código de barras;
  - uma última máscara troca qualquer sequência de 20 ou mais dígitos por "[número oculto]".
- A chave de API fica só no servidor (variável de ambiente ou `.env`). A página só fala com a API do Ledger; o modelo é chamado pelo servidor.
- `/api/base` devolve só o que é público (versão e datas); o caminho do cadastro no servidor não sai.
- Sessões e conversas ficam em memória: reiniciar o servidor desfaz as sessões abertas. Em produção, com mais de uma instância, elas iriam para um armazenamento compartilhado (Redis, por exemplo).

### Base de demonstração
`demo.py` monta uma base sintética: 3 pessoas, 4 fornecedores e 5 pagamentos inventados, com CNPJs na faixa 99.9xx e e-mails `@demo.example`. Ela passa pelo mesmo `atualizar` da base real e serve para os testes do chat, para as capturas de tela e para o `scripts/demo_dado_novo.py`.

## Próximos passos (fora do escopo desta entrega)

- **Recalibrar as faixas de semelhança de nomes.** Os cortes (≥ 88 alta, 80–88 baixa) foram medidos nesta base: o erro de digitação mais baixo dá 88,9 e o inexistente mais alto 83,3. Com fornecedores novos chegando, a margem pode mudar. O passo seguinte é remedir a distribuição a cada versão da base e alertar quando um inexistente encostar na faixa alta.
- **Carga em tempo real.** Hoje a atualização roda em lote (agendador ou evento de arquivo) e remonta a base inteira, em cerca de 1 min para 150 mil registros. Para tempo real seria preciso deduplicar de forma incremental (por protocolo afetado), sem perder a garantia de que o incremental dá o mesmo que o completo.
- **Ler comprovantes em PDF ou imagem.** Hoje esses arquivos vão para a quarentena. Um leitor com OCR ou um modelo de visão poderia extrair os campos, mas os registros extraídos deveriam entrar marcados como de origem menos confiável até haver conferência.
