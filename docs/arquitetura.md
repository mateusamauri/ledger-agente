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

   Quando a busca não acha nada e a data pedida está perto ou depois de `pagamentos_ate` (folga de 3 dias), a resposta avisa que o pagamento pode ainda não ter chegado. A ação continua `escalar`.
6. **Agente (`agente.py`, `llm/`).** Laço de tool use com o SDK oficial, ou com o Ollama para rodar localmente. As travas são as mesmas do decisor por regras.
7. **Operação.**
   - `rodar_agente.py` é retomável: pula os pedidos já decididos e, com `--reprocessar-versao-antiga`, refaz os decididos com uma base antiga;
   - `execucoes.jsonl` registra a deriva de cada execução.

   Ver `docs/operacao.md`.

## Próximos passos (fora do escopo desta entrega)

- **Recalibrar as faixas de semelhança de nomes.** Os cortes (≥ 88 alta, 80–88 baixa) foram medidos nesta base: o erro de digitação mais baixo dá 88,9 e o inexistente mais alto 83,3. Com fornecedores novos chegando, a margem pode mudar. O passo seguinte é remedir a distribuição a cada versão da base e alertar quando um inexistente encostar na faixa alta.
- **Carga em tempo real.** Hoje a atualização roda em lote (agendador ou evento de arquivo) e remonta a base inteira, em cerca de 1 min para 150 mil registros. Para tempo real seria preciso deduplicar de forma incremental (por protocolo afetado), sem perder a garantia de que o incremental dá o mesmo que o completo.
- **Ler comprovantes em PDF ou imagem.** Hoje esses arquivos vão para a quarentena. Um leitor com OCR ou um modelo de visão poderia extrair os campos, mas os registros extraídos deveriam entrar marcados como de origem menos confiável até haver conferência.
