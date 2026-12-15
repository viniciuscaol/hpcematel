# Monitoramento integrado

O painel fica em `/monitoramento` e usa a sessão existente do Help Desk. A rota HTML e todas as APIs exigem papel `ADMIN` ou `TECNICO`; usuários CAC recebem HTTP 403 mesmo acessando a URL diretamente.

## Coleta SSH

A API executa uma coleta SSH a cada 5 segundos (ajustável por `MONITOR_POLL_INTERVAL`). O servidor monitorado não precisa instalar agente: são consultados `/proc/stat`, `/proc/meminfo`, `/proc/loadavg`, `/proc/uptime` e `ps`. O cliente rejeita hosts desconhecidos e exige a chave do host previamente cadastrada em `known_hosts`.

Variáveis:
- `MONITOR_SSH_HOST`, `MONITOR_SSH_PORT`, `MONITOR_SSH_USER`
- `MONITOR_SSH_KEY`, `MONITOR_SSH_KNOWN_HOSTS`, `MONITOR_SSH_KEY_PASSPHRASE`
- `MONITOR_POLL_INTERVAL` (padrão 5 segundos)

No Kubernetes, crie um Secret chamado `monitoramento-ssh` em cada namespace, contendo `id_rsa` e `known_hosts`. O Deployment monta os arquivos em `/run/monitoramento-ssh`. O Secret `monitoramento-secrets` recebe as configurações sensíveis; `helpdesk-secrets` continua fornecendo a chave de API do WAHA.

## Watchdog da sessão WAHA

O Deployment independente `waha-watchdog` monitora a sessão `default` pela
API interna do Service `waha`. Ele usa somente a chave `WAHA_API_KEY` do
Secret `helpdesk-secrets`; não acessa o banco de dados nem expõe a API WAHA.

- Consulta o estado a cada 30 segundos.
- Só considera recuperação quando recebe `FAILED` em três consultas
  consecutivas. Estados como `STARTING`, `STOPPED`, `SCAN_QR` ou estados
  desconhecidos não provocam restart automático.
- Uma falha de rede, timeout ou erro HTTP ao consultar a API é tratada como
  estado desconhecido: zera a sequência e nunca provoca restart.
- Ao confirmar `FAILED`, chama uma vez
  `POST /api/sessions/default/restart` e consulta a sessão a cada 5 segundos,
  por até 120 segundos, aguardando `WORKING`.
- Depois de solicitar um restart, aplica cooldown de 15 minutos para evitar
  tentativas repetidas. O cooldown fica em memória do processo; uma recriação
  do pod reinicia esse contador.
- O resultado e as falhas ficam nos logs do pod. O watchdog não considera
  `WORKING` uma prova de entrega de mensagens: monitoramento de ACK/entrega
  é uma etapa separada.
- Os alertas usam `WAHA_GRUPO_MONITORAMENTO_ID`, lido opcionalmente do Secret
  `helpdesk-secrets`; não usam o grupo da Diretoria.
- Quando confirma `FAILED`, o watchdog registra os eventos `WAHA OFFLINE`
  e `RECUPERAÇÃO INICIADA`. Ao confirmar o retorno, envia também
  `WAHA RESTABELECIDO`; se não recuperar no prazo, registra
  `FALHA NA RECUPERAÇÃO`.
- Como o próprio WAHA pode estar indisponível para envio durante a falha, os
  alertas ficam pendentes em memória e são enviados quando a sessão voltar a
  `WORKING`. Se o pod do watchdog for recriado antes disso, esses alertas
  pendentes em memória são perdidos. Se a sessão nunca voltar, o próprio
  WhatsApp não poderá transportar o alerta de indisponibilidade; seria
  necessário um canal externo independente para isso.
- Se `WAHA_GRUPO_MONITORAMENTO_ID` não estiver configurado no Secret, o
  monitoramento e a recuperação continuam funcionando, mas os alertas ficam
  desabilitados.

Consulta operacional:
```sh
kubectl -n chamados-cematel logs deployment/waha-watchdog --since=1h
kubectl -n chamados-cematel get deployment waha-watchdog
```

O watchdog é aplicado somente em produção pelo workflow `Build e Deploy`,
após a atualização do backend e aprovação do environment `producao`.
A imagem é a mesma imagem versionada do Help Desk, com o comando do container
sobrescrito para executar somente o processo de monitoramento.

## Alertas de CPU pelo WAHA

Configure `WAHA_GRUPO_MONITORAMENTO_ID` no Secret `helpdesk-secrets` de produção com o mesmo valor de `WAHA_GRUPO_ID` (grupo operacional de chamados). Não use `WAHA_GRUPO_DIRETORIA_ID`. O envio usa a URL e a sessão WAHA já definidas no ConfigMap `helpdesk-config`. A aplicação reutiliza a sessão WAHA existente.

- CPU acima de 30%: alerta ⚠️.
- CPU acima de 50%: urgência 🚨.
- CPU abaixo de 25%: normalização ✅.
- Uma mensagem é enviada ao mudar de faixa; não há repetição a cada coleta de 5 segundos. A faixa só volta a normal quando CPU cai abaixo de 25%, reduzindo oscilações.
- Toda mensagem de alerta contém a senha vigente do botão de emergência.
- Alertas de monitoramento podem ser entregues 24 horas; notificações normais de chamados continuam respeitando a janela comercial existente.

## Alertas de queda e restabelecimento das WANs

O serviço consulta a métrica existente `cematel_icmp_success` no Prometheus, agrupada por operadora. Uma WAN é considerada disponível quando ao menos um dos destinos monitorados responde; ausência de séries ou falha de comunicação com o Prometheus não é interpretada como queda.

- A verificação roda a cada 15 segundos. Uma queda só é confirmada após 1 minuto completo sem resposta contínua; o alerta pode levar até cerca de 15 segundos adicionais para ser emitido por causa do intervalo de consulta. Se a conectividade voltar antes de completar 1 minuto, a oscilação é descartada e nenhuma mensagem é enviada. O retorno é notificado quando a resposta é restabelecida.
- Na primeira leitura de cada operadora, o serviço apenas registra a linha de base, sem gerar uma notificação retroativa.
- Na queda, envia 🚨 com a operadora e o horário.
- No retorno, envia ✅ com a operadora, horário e duração aproximada da indisponibilidade.
- O último estado fica persistido no banco, evitando duplicações após reinicializações.
- As mensagens usam `WAHA_GRUPO_MONITORAMENTO_ID` e a fila existente, com envio permitido 24 horas. Não incluem a senha do botão de pânico.
- Não cria coletores, probes, rotas ou alterações no MikroTik; utiliza somente a métrica já coletada.

## Botão de pânico e senha rotativa

O botão exige a frase exata `REINICIAR`, uma sessão autenticada de ADMIN/TECNICO e a senha dinâmica. O backend executa exclusivamente o caminho absoluto definido em `MONITOR_PANIC_SCRIPT`; não há entrada para comandos livres.

Configurações no Secret `monitoramento-secrets`:
- `MONITOR_PANIC_PASSWORD`: senha inicial exclusiva, com pelo menos 16 caracteres. É usada apenas para inicializar a credencial.
- `MONITOR_PANIC_ENCRYPTION_KEY`: chave Fernet para cifrar a senha vigente persistida no banco.
- `MONITOR_PANIC_SCRIPT`: caminho absoluto do script remoto.
- `MONITOR_PANIC_SUDO=true`: usa `sudo -n` sem solicitar senha.

Gere a chave Fernet uma única vez em ambiente confiável e guarde-a no gerenciador de segredos:
```sh
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

A primeira inicialização grava a senha inicial cifrada no banco e envia a credencial ao grupo operacional. Após cada acionamento autenticado, a senha anterior é invalidada e uma nova senha aleatória é gerada e enviada ao mesmo grupo junto com o nome de quem acionou, horário e resultado. As mensagens de alerta de CPU seguintes repetem a senha vigente para facilitar sua localização no grupo. A senha nunca é incluída na auditoria ou nos logs da aplicação.

A senha é compartilhada com todos os participantes do grupo operacional; qualquer integrante que veja a mensagem poderá conhecê-la. O endpoint continua exigindo papel ADMIN/TECNICO, frase de confirmação e limitação de tentativas. A senha é renovada após uma tentativa autenticada de execução, inclusive se o script retornar falha.

Se usar sudo, autorize no servidor monitorado somente o script específico, sem curingas e sem permitir comandos arbitrários. Valide o script manualmente antes de habilitar o botão. Há limite de 5 tentativas por minuto e intervalo mínimo de 120 segundos entre acionamentos.

## Fila WAHA e operação 24h

Alertas críticos são gravados na mesma fila persistente de mensagens do Help Desk, mas marcados para envio fora do horário comercial. Falhas de entrega permanecem na fila e usam o mecanismo existente de novas tentativas. A configuração do grupo de monitoramento é independente dos grupos de chamados e da gerência.

## Antes de habilitar em produção

1. Configurar o Secret SSH, o grupo operacional e as credenciais em homologação.
2. Validar coleta e alertas com carga controlada acima de 30% e 50%.
3. Confirmar a mensagem de normalização e que não há duplicação por coleta.
4. Testar a rotação com script inofensivo de homologação.
5. Conferir que a senha antiga deixa de funcionar e que a nova aparece no grupo.
6. Revisar sudo e o procedimento de retorno.
7. Só então configurar o script real e aprovar a implantação em produção.

## Resumo de rede e WAN

A página `/monitoramento` também apresenta qualidade dos destinos e consumo agregado das WANs a partir do Prometheus existente. A API `GET /api/monitoramento/rede` exige papel `ADMIN` ou `TECNICO`, assim como as demais rotas do painel.

A URL é configurada por `PROMETHEUS_URL`; o padrão no código é `http://10.42.1.1:9095`. O backend executa consultas de leitura às métricas `cematel_icmp_rtt_ms`, `cematel_icmp_loss_percent`, `cematel_icmp_success` e `cematel_host_bytes_total`. A taxa de tráfego usa janela de 5 minutos e é exibida em Mbps. Esses valores representam consumo agregado dos dispositivos monitorados, não teste de velocidade ou capacidade contratada.

A consulta é independente da coleta SSH. Se o Prometheus estiver indisponível, o painel de rede informa a falha sem interromper o monitoramento do servidor. O navegador atualiza esse resumo a cada 15 segundos.
