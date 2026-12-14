# Operação do Ledger: manter a base de pagamentos atualizada

Ledger é o nome do agente de comprovantes (o pacote Python continua `agente_comprovantes`).

Tudo roda com Python, Parquet e DuckDB, sem servidor, banco externo nem monitor de pasta. Quem dispara a atualização é um agendador do sistema operacional ou o evento de chegada de arquivo da plataforma onde isso for implantado.

> **Aviso:** a imagem Docker (`Dockerfile`, `docker/entrypoint.sh`) e os exemplos com `docker run` abaixo **não foram testados**: o Docker não está instalado na máquina onde o projeto foi desenvolvido. Os comandos com Python direto foram executados e testados.

## O que a atualização faz

`scripts/atualizar_base.py` (ou `docker run … atualizar`):

1. Lista os arquivos da pasta de entrada (`ENTRADA_PAGAMENTOS`). Nunca move nem apaga nada.
2. Calcula o sha256 de cada arquivo:
   - arquivo novo ou alterado: é lido;
   - arquivo idêntico a um já lido: reaproveita o cache em `data/processado/lidos/`;
   - arquivo que sumiu: sai da base e entra no relatório.
3. Padronização, deduplicação e marcas são **sempre** refeitas sobre todos os registros. Por isso adicionar arquivos aos poucos dá exatamente o mesmo resultado que montar tudo de uma vez.
4. Confere os invariantes:
   - todo registro lido está na base ou marcado;
   - cada protocolo aparece uma única vez;
   - os rodapés foram conferidos;
   - nenhum pagamento não confiável fica liberado para envio.

   Se algum falhar, a base nova vai para `data/processado/_bloqueada/` e a anterior continua publicada.
5. Publica trocando os arquivos (`os.replace`), com `versao.json` por último. O agente confere `versao.json` a cada pedido e passa para a base nova sem reiniciar.

Rodar duas vezes seguidas sem mudança não relê nada e não muda nada: a execução dura cerca de 1 s. Uma trava (`data/processado/.atualizar.trava`) impede duas execuções simultâneas; uma trava com mais de 2 h é tratada como de uma execução que morreu.

Log: `data/processado/logs/atualizar.log`. Relatório: `data/processado/qualidade_dados.md`, com a Parte 1 (Invariantes) e a Parte 2 (Retrato).

## Códigos de saída, o que monitorar e quem é acionado

| Código | Significado | Efeito na base | Quem é acionado |
|---|---|---|---|
| 0 | ok (publicada ou sem mudança) | nova versão no ar, ou nada mudou | ninguém; só registrar |
| 1 | alerta: arquivo novo em quarentena (layout ou extensão desconhecida, arquivo ilegível, sem registro aproveitável) **ou** outra atualização ainda em curso | o restante foi publicado normalmente | time de dados, em horário comercial: ver o motivo no relatório e combinar com quem envia o arquivo |
| 2 | bloqueada: invariante quebrada, ou entrada/cadastro inexistentes | **nada trocado**; a base anterior continua no ar | plantão de dados, imediatamente: comparar `_bloqueada/qualidade_dados.md` com o publicado |

Monitorar também:
- a idade de `pagamentos_ate` e `atualizada_em` em `versao.json`. Se a base não muda há mais de 1 dia útil, a chegada dos arquivos parou;
- `saida/execucoes.jsonl`, preenchido a cada execução do agente: proporção de cada ação, travas acionadas, falhas, divergências contra as regras e custo. O próprio `rodar_agente.py` imprime `ALERTA DE DERIVA` quando a proporção de escalar ou de divergências muda mais de 10 pontos percentuais em relação à execução anterior;
- falhas do agente (`falha` nos rastros). Uma falha sempre vira `escalar`, então um pico de falhas aparece como um pico de escalar.

## Agendar

### Linux (cron), de hora em hora
```cron
# m h dom mon dow
5 * * * *  cd /opt/agente && ENTRADA_PAGAMENTOS=/dados/entrada .venv/bin/python scripts/atualizar_base.py >> /var/log/agente_cron.log 2>&1 || logger -t agente "atualizar_base saiu com $?"
```
Com Docker:
```cron
5 * * * *  docker run --rm -v /dados:/app/data agente-comprovantes atualizar
```

### Windows (Agendador de Tarefas)
```powershell
schtasks /Create /TN "AgenteComprovantes\AtualizarBase" /SC HOURLY /MO 1 /ST 00:05 `
  /TR "cmd /c cd /d C:\agente && set ENTRADA_PAGAMENTOS=D:\entrada && .venv\Scripts\python.exe scripts\atualizar_base.py"
```
O "Último resultado" da tarefa mostra o código de saída (0, 1 ou 2); um alerta pode ser ligado a ele.

### Na chegada do arquivo (nuvem ou Airflow)
Num ambiente de nuvem, o gatilho natural é o evento de "objeto criado" do bucket onde o banco ou o ERP deposita os arquivos (S3 Event Notification, GCS Pub/Sub, Azure Event Grid). Esse evento chama uma função ou um job de contêiner que roda `atualizar` sobre o bucket montado ou copiado. Como a atualização é idempotente e tem trava, vários eventos em sequência (lote de 20 arquivos chegando de uma vez) não fazem mal: o primeiro publica, e os seguintes ou encontram a trava (código 1) ou não acham mudança (código 0). Uma alternativa melhor é agrupar os eventos por alguns minutos (debounce) antes de chamar. No Airflow, um `FileSensor` ou um sensor de bucket seguido de um `BashOperator`/`DockerOperator` com `atualizar` faz o mesmo papel, e o código de saída 2 deve falhar a task para disparar o alerta do DAG.

## Chat (API e página)

```bash
python scripts/servidor.py                          # http://127.0.0.1:8000; base em data/processado, saídas em saida/
python scripts/servidor.py --host 0.0.0.0           # aceitar conexões de outras máquinas (atrás de um proxy com HTTPS)
docker run --rm -p 8000:8000 -v /dados:/app/data -v /saidas:/app/saida agente-comprovantes chat   # não testado
```
As variáveis `PASTA_PROCESSADO`, `CADASTRO` e `PASTA_SAIDA` trocam as pastas. `LEDGER_VISAO_FINANCEIRO=1` liga o "Como decidi" (só numa instância do financeiro). `LEDGER_MOTOR` escolhe o motor de quem pede (`regras`, o padrão, `ollama` ou `claude`); se ele estiver indisponível, o servidor usa o de regras e registra um aviso no log (`ledger.api`), que vale monitorar.

- `GET /health` serve para o balanceador ou o orquestrador saber se a instância está de pé.
- Sessões ficam em memória: reiniciar o servidor pede um novo login. Com mais de uma instância, elas precisariam de um armazenamento compartilhado (ou de afinidade de sessão no balanceador).
- Em produção, o servidor fica atrás de um proxy com HTTPS; aí o cookie de sessão deve ganhar `Secure`.

O que monitorar:
- `saida/fila_humana.csv`: é a fila do financeiro enquanto não houver integração com a ferramenta de chamados;
- `saida/rastros_chat.jsonl`: guarda cada decisão do chat, com o motor, o tempo e o custo.

Os dois trazem o texto dos pedidos e ficam fora do git.

## Pontos de integração (documentados, não implementados)

| Ponto | Hoje no case | Em produção |
|---|---|---|
| Chegada dos pagamentos | pasta local (`ENTRADA_PAGAMENTOS`) | arquivos de retorno do banco (CNAB/extrato) ou exportação do ERP depositados num bucket ou SFTP; a pasta passa a ser essa área de pouso, somente leitura para o agente |
| Identidade do solicitante | e-mail ou id do Slack conferido no cadastro (`centros_de_custo.xlsx`); no chat, a pessoa escolhida na lista do cadastro (`POST /api/entrar`, simula o login) | login único (SSO/OIDC) da empresa; a área vem do diretório de RH (SCIM), não de uma planilha |
| Fila do financeiro | `escalar` fica em `saida/predicoes.csv` | criar o chamado na fila do financeiro (Jira Service Management, ServiceNow etc.) com a justificativa e o rastro |
| Chave da API | `.env` local ou variável de ambiente no contêiner | cofre de segredos (AWS Secrets Manager, Azure Key Vault, Vault), injetado como variável de ambiente no início do job; nunca no código nem na imagem |
| Comprovante enviado | protocolo e arquivo na predição | anexar o PDF do comprovante do sistema do banco, com registro de quem recebeu o quê |
