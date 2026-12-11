# Implantação, tarefas agendadas e rollback

Estado: **plano**. Nada disto foi executado em servidor real; o que foi verificado está marcado.

## Pré-requisitos (checklist antes da primeira implantação)
- [ ] Variáveis de ambiente definidas (ver `.env.example`): `SECRET_KEY` (nova, 50+ caracteres aleatórios), `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS`, `DB_*`, `PROXIES_CONFIAVEIS`, `TRUST_PROXY_SSL_HEADER=true` (só atrás de proxy que sobrescreve `X-Forwarded-Proto`), `ADMIN_URL` diferente do padrão `admin/` (a aplicação recusa o padrão), `REDIS_URL`, `IA_HABILITADA=false` salvo decisão contrária.
- [ ] Segredos em gerenciador de segredos (não em arquivo versionado nem na imagem). Nenhuma senha padrão.
- [ ] PostgreSQL gerenciado ou dedicado, com backup agendado e **restauração ensaiada** (`docs/PRODUCAO.md`).
- [ ] Proxy reverso com TLS; porta da aplicação fechada ao resto; `Host` correto enviado também pelas verificações de saúde (host fora de `ALLOWED_HOSTS` recebe 400).
- [ ] Armazenamento persistente para `media/` (uploads), se houver, com backup.
- [ ] Proteção da `main` aplicada (`docs/PROTECAO_MAIN.md`) e implantação só a partir de tag/commit com CI verde.

## Passos de implantação
1. Backup comprovado do banco: `python scripts/backup_pg.py fazer --destino ...` e `verificar` (ponto de retorno).
2. Construir a imagem a partir do commit com CI verde; guardar o identificador (tag com o hash do commit).
3. Aplicar migrações: `python manage.py migrate --noinput` em contêiner de uma só execução, ANTES de trocar os servidores. Migrações devem ser compatíveis com a versão anterior do código (adicionar antes de remover; nunca renomear coluna numa só etapa).
4. Subir a nova versão e esperar `/saude/pronto/` = 200.
5. Conferir: `/saude/`, login, uma tela de cada perfil, `X-Request-ID` nos logs.
6. Só então desligar a versão antiga.

## Rollback
- **Código:** reimplantar a imagem anterior (tag guardada no passo 2). Funciona sem tocar no banco se a migração foi compatível com a versão anterior (regra do passo 3).
- **Migração incompatível ou dado corrompido:** restaurar o backup do passo 1 (`pg_restore`) num banco novo, apontar a aplicação para ele e reimplantar a imagem anterior. Perde-se o que foi gravado após o backup; por isso implantar fora do horário de uso e registrar o horário.
- Não executar `migrate` para trás em produção sem ensaio prévio; não há migrações reversíveis garantidas.
- **Não verificado:** tempo de restauração com base real (RTO), rollback em ambiente real.

## Tarefas agendadas (a configurar no agendador da infraestrutura: cron, systemd timer, CronJob etc.)
| Tarefa | Comando | Frequência sugerida |
|---|---|---|
| Limpar tokens OAuth expirados | `python manage.py cleartokens` (unidade `deploy/agendamento/aprendix-limpeza.*`) | diária 04:00 |
| Limpar tentativas de login antigas | `python manage.py limpar_tentativas_login --dias 30` | diária |
| Backup cifrado + verificação + retenção | `scripts/rotina_backup.sh` (unidade `deploy/agendamento/aprendix-backup.*`) | diária 03:00 |
Os dois primeiros comandos foram executados localmente com a configuração de produção (rodam sem erro, saída em JSON). Decidido: horários, retenção e unidades em `deploy/agendamento/` (README com a instalação); a instalação num servidor real está **pendente** (infraestrutura). A retenção de `RegistroAuditoria` é separada (append-only; política de retenção a definir com o controlador de dados, LGPD).

## Verificado nesta etapa (sem Docker)
Simulação local da produção com `config.settings.prod`, gunicorn (2 workers), PostgreSQL 16: `collectstatic`, `migrate`, `check --deploy --fail-level WARNING` sem avisos; `/saude/` e `/saude/pronto/` = 200 com `Host` correto e 400 com host inválido; HTTP puro = 301 e com `X-Forwarded-Proto: https` = 200; estáticos servidos; HSTS, CSP, `X-Frame-Options`, `nosniff`, `Referrer-Policy` e cookie CSRF `Secure`; página 404 sem detalhes de depuração; logs JSON com `request_id`. O job `imagem` do CI repete isso com a imagem Docker de verdade (primeira execução real do `Dockerfile`).
Observação de endurecimento: o administrador responde em `/admin/` enquanto `ADMIN_URL` for o padrão; trocar em produção.
