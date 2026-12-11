# Produção: backup, restauração e checklist (Fase 10)

Este documento cresce a cada passo da Fase 10. Cada item diz se foi **executado** ou está **pendente**.

## Backup e restauração (executado em ambiente local)

Ferramenta: `scripts/backup_pg.py` (pg_dump/pg_restore). Princípio: **backup que nunca foi restaurado não é backup.**

```
python scripts/backup_pg.py fazer --destino /caminho/seguro --cifrar-para age1...   # dump CIFRADO + manifesto
python scripts/backup_pg.py verificar /caminho/seguro/<arquivo>.dump.age --identidade /cofre/chave-privada.txt
python scripts/backup_pg.py limpar --destino /caminho/seguro --aplicar            # retenção
```
- `fazer` usa um snapshot único do banco (REPEATABLE READ): o manifesto (linhas e hash do conteúdo de cada tabela) descreve exatamente o dump, mesmo com o sistema em uso. Arquivos saem com permissão 600 e a pasta com 700.
- `verificar` confere o SHA-256 do arquivo, restaura num banco temporário NOVO (o banco de origem nunca é tocado), compara tabela por tabela com o manifesto e remove o temporário. Código de saída 1 se algo diferir.
- Prova local (confirmado, versão sem cifra; a cifrada está abaixo): esquema real do Aprendix, 55 tabelas e 15.178 linhas restauradas e conferidas; o banco restaurado abre no Django com `migrate --check` sem pendências. 9 testes (`tests/test_backup.py`) cobrem ciclo completo, arquivo corrompido, dump trocado com hash "ajustado", manifesto adulterado, escrita durante o backup, permissões e senha fora da saída; 7 mutações do script são detectadas.

### Decisões tomadas em 10/12/2026 (por delegação do dono do projeto)
- **Cifragem:** obrigatória, com `age`. O dump vai direto do `pg_dump` para o `age`: nunca existe em disco sem cifra. No servidor fica só a chave PÚBLICA; a privada fica fora (cofre/offline) e só é usada em `verificar`/restauração. Sem `--cifrar-para` o script se recusa (exceto `--sem-cifra`, só para testes). Sem a chave privada `verificar` confere apenas o hash e devolve "INCOMPLETO" (código 2): nunca declara o backup comprovado.
- **Retenção:** 30 diários + 12 semanais (`limpar`, simulação por padrão, `--aplicar` para apagar); nunca apaga o mais recente nem o mais recente verificado; só toca em arquivos com o nome do padrão.
- **RPO:** 24 h (backup diário às 03:00). **RTO alvo:** 4 h — é uma META NÃO MEDIDA (ver abaixo). Para RPO menor seria preciso arquivamento de WAL/PITR (não implementado).
- **Agendamento:** `scripts/rotina_backup.sh` (fazer → verificar → limpar; falha se qualquer etapa falhar) e unidades systemd em `deploy/agendamento/` (backup 03:00, limpeza de tokens/tentativas 04:00, alerta em falha). Alternativa em cron no README de lá.
- **`ADMIN_URL`:** o padrão `admin/` é recusado em produção (a aplicação não inicia).
- Verificado: rotina completa executada localmente com o esquema real (55 tabelas, 2.517 linhas cifradas, verificadas por restauração e retenção aplicada); com chave privada inexistente a rotina falha (código 1). 24 testes de backup/cifra/retenção e 12 mutações mortas (3 sobreviventes iniciais viraram testes).

### O que NÃO está resolvido
- **Execução em ambiente real:** unidades systemd não executadas num systemd real; cópia dos backups para FORA do servidor (outra conta/região) e a guarda da chave privada são tarefas de infraestrutura/pessoas. Perder a chave privada = perder todos os backups.
- **RTO real:** restauração só testada em PostgreSQL 16 local com base pequena; não há medição com base de produção nem com outra versão do PostgreSQL. Ensaiar mensalmente.
- O manifesto prova integridade do conteúdo das tabelas, não a semântica dos dados; não cobre papéis, extensões nem configuração do servidor.
- O backup não inclui arquivos enviados (`media/`) nem segredos.
- Dados pessoais permanecem nos backups até a retenção expirar: pedidos de eliminação (LGPD) precisam considerar esse prazo; política a definir com o controlador de dados.

## IP do cliente atrás de proxy (executado, testado)
`apps/auditoria/ip.py::ip_do_cliente` é o ÚNICO ponto que lê o IP (login, OAuth, limite da API, auditoria). Configuração: `PROXIES_CONFIAVEIS` (CIDRs, vírgula). Vazio (padrão) = nunca confia em `X-Forwarded-For`. Com proxies: só se a conexão direta vier de uma rede listada o cabeçalho é lido, da direita para a esquerda, pulando proxies confiáveis; o primeiro endereço que não é de proxy é o cliente; entradas forjadas à esquerda e cabeçalho malformado são ignoradas. Rede inválida na configuração impede a aplicação de iniciar.
- **Requisito de implantação (NÃO verificável aqui):** o proxy real (nginx, ALB etc.) precisa ACRESCENTAR o IP da conexão ao `X-Forwarded-For` (comportamento padrão de `$proxy_add_x_forwarded_for`) e a aplicação só pode ser alcançada pelo proxy (porta fechada ao resto). Se o proxy substituir o cabeçalho, também funciona; se repassar o do cliente sem acrescentar, o limite fica burlável.
- Habilitar o limite de login por IP em produção só depois de configurar isto; sem proxy declarado, todos os usuários compartilham o IP do proxy.
- Não verificado: proxy real, IPv6 em produção, CDN com vários saltos.

## Logs, identificador de requisição e saúde (executado, testado)
- `config/logs.py`: JSON de uma linha por evento (`LOG_FORMATO=json`, padrão em produção; texto em desenvolvimento), `request_id` em todo log (aceita `X-Request-ID` do chamador só se casar `^[A-Za-z0-9._-]{8,64}$`; senão gera outro) e devolve o id no cabeçalho `X-Request-ID`. Log de acesso (`aprendix.acesso`): método, caminho, status, duração e id numérico do usuário; **nunca** query string, corpo, cookies, e-mail ou nome. Quebra de linha em mensagem não forja outro evento.
- `/saude/` (processo vivo) e `/saude/pronto/` (banco acessível, 503 sem detalhe) já existiam; agora estão isentas do redirecionamento HTTPS (`SECURE_REDIRECT_EXEMPT`) para o balanceador verificar por HTTP puro. Nada além disso é isento (testado).
- NÃO verificado: coletor de logs real, retenção e acesso restrito aos logs (tracebacks podem citar mensagens de exceção), alertas e métricas (latência, taxa de erro), correlação com o proxy.

## Análise estática (SAST)
Duas camadas no CI: `ruff` com regras `S` (flake8-bandit) e `bandit -ll` (falha em severidade média ou alta). Estado em 10/12/2026: 0 achados altos; 1 médio (`mark_safe` do SVG do QR de MFA), revisado e marcado com `nosec` — o SVG é gerado pelo `segno` e um teste (`test_qr_nao_leva_dado_do_usuario_para_o_html`, mutação morta) garante que nada do usuário entra nele. Os 12 achados baixos (falsos positivos `B105` em flags booleanas das configurações, `random` dos dados fictícios, `subprocess` do script de backup com argumentos fixos) não falham o CI. SAST não prova ausência de vulnerabilidades; não há DAST nem teste de intrusão.

## Cache compartilhado (Redis) — decisão do usuário em 10/12/2026
- `REDIS_URL` é **obrigatória** em produção (a aplicação não inicia sem ela): limites de requisição (OAuth e API) precisam de contador compartilhado entre processos. Desenvolvimento e testes usam memória (`config/settings/test.py` força memória mesmo com `REDIS_URL` no ambiente).
- Contador atômico (`apps/api/contador.py`: `add`+`incr` do Redis); testado contra um Redis real (40 requisições simultâneas, limite 10 → exatamente 10 passam; dois clientes independentes compartilham o contador) e no CI com serviço Redis.
- **Redis indisponível = falha aberta**, com erro no log (`Cache indisponível...`): a plataforma continua atendendo, mas durante a queda os limites de OAuth e API NÃO valem. O limite de tentativas de login e as regras acadêmicas usam o banco, não o Redis, e continuam valendo. Criar alerta sobre essa mensagem de erro. Timeouts de 2 s evitam travar requisições.
- Requisitos de implantação (não verificáveis aqui): Redis com senha e TLS (`rediss://`), acessível só pela rede interna, sem persistência obrigatória (os contadores são descartáveis), `maxmemory-policy` que não apague contadores sob pressão (ex.: `volatile-ttl`), uma instância gerenciada ou com réplica se a disponibilidade dos limites importar.
- Fora do Redis, de propósito: o disjuntor das integrações (estado curto por processo; cada processo protege a si mesmo).
- Não verificado: Redis em produção (TLS, senha, failover), latência real.

## Checklist de produção (pendente, será preenchido nos próximos passos)
- [ ] Docker: o job `imagem` do CI (novo) constrói e executa a imagem; ver resultado do CI. `docker-compose.yml` (desenvolvimento) segue não executado.
- [x] Plano de implantação e rollback: `docs/IMPLANTACAO.md` (plano; não executado em servidor real).
- [x] Cache compartilhado (Redis) para os limites; disjuntor continua por processo (documentado). [ ] Provisionar o Redis real.
- [x] IP real atrás de proxy confiável (código e testes; falta configurar `PROXIES_CONFIAVEIS` e validar com o proxy real).
- [x] Agendamento decidido e arquivos prontos (`deploy/agendamento/`); [ ] instalar no servidor real.
- [x] Logs estruturados com `request_id` e health checks (código e testes). [ ] Monitoramento, métricas e alertas.
- [ ] CI/CD: verificação de dependências, análise estática, imagem; deploy só com autorização explícita.
- [ ] Proteção da branch `main`: autorizada, **não aplicada** (ver docs/PROTECAO_MAIN.md).
- [ ] Plano de implantação e de rollback.
