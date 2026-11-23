# Status geral

Atualizado em 23/11/2026.

## Fase atual: 4 — Núcleo e segurança (parcial)

PRs abertos, aguardando revisão: #1 (Fase 3), #2 (Fase 4, 1ª fatia, base no #1) e o desta fatia (login, base no #2). Nenhum foi integrado à `main`.

**Fase 3** (estrutura, CI, Docker): PR #1, aguardando aprovação.
**Fase 4, primeira fatia** (esta branch, empilhada sobre a da Fase 3): identidade, instituições, vínculos, política de acesso por escola e auditoria append-only.

### Entregue na primeira fatia da Fase 4
- `identidade`: usuário customizado com login por e-mail (gravado em minúsculas, único sem diferenciar caixa, restrição também no banco), senha sempre com hash, conta sem senha utilizável por padrão.
- `instituicoes`: `Rede`, `Escola`, `Vinculo` (papel + escopo + vigência), com restrições no banco (papel coerente com o escopo, fim >= início, um vínculo ativo por usuário/papel/escopo, INEP único na rede).
- Camada única de políticas (`policies.py`): sem vínculo vigente não há acesso; `is_superuser` não concede acesso a dados escolares; fora do escopo = 404 (indistinguível de id inexistente); com vínculo e papel insuficiente = 403.
- `auditoria`: registro append-only, bloqueado no ORM e por gatilho no PostgreSQL; sanitiza chaves sensíveis; IP só de `REMOTE_ADDR`.
- Endpoints provisórios (`/escolas/`, `/escolas/<id>/`, `/escolas/<id>/renomear/`) que exercitam políticas, auditoria e `select_for_update`. A API versionada e as telas vêm nas Fases 6 e 7.

### Verificado (PostgreSQL 16 local, Python 3.13, Django 6.1.3)
- 69 testes passando em PostgreSQL (em SQLite: 68 passam e 1, o do gatilho, é pulado), `ruff`, `manage.py check`, `makemigrations --check`, `check --deploy`.
- Migration do gatilho aplica, reverte e reaplica.
- **Teste de mutação manual**: sabotei a política de escopo (13 falhas), a vigência do vínculo (2) e o 403 por papel (1); a suíte detectou as três. Isso foi feito à mão e **não está no CI**.
- CI no GitHub (PR #2, PostgreSQL 17): jobs de testes e de segredos verdes, incluindo `pip-audit`.

### Segunda fatia da Fase 4: login e limite de tentativas (branch `fase-4/login-limite-tentativas`)
- Tela de login e logout (`/entrar/`, `/sair/`; logout só por POST), página acessível (rótulos, `autocomplete`, `role="alert"`, foco visível, sem script).
- Limite de tentativas por e-mail (5) e por IP (20) numa janela de 15 min, configurável por variável de ambiente. Vale para e-mails inexistentes (não revela quais contas existem); durante o bloqueio a senha nem é verificada (HTTP 429); login com sucesso zera as falhas do e-mail.
- Auditoria de `login.sucesso` e `login.falhou` (só o e-mail digitado, nunca a senha); tentativas bloqueadas não geram novos registros.
- Comando `limpar_tentativas_login` para descartar tentativas antigas.
- Redirecionamento pós-login só para endereços internos.

**Verificado:** 95 testes em PostgreSQL 16 (94 + 1 pulado em SQLite); teste de mutação manual com 5 sabotagens (bloqueio desligado, IP vindo de `X-Forwarded-For`, e-mail sem normalizar caixa, sucesso sem zerar a contagem, limite 5→50), todas detectadas (8, 1, 1, 1 e 6 falhas); teste em navegador real (Chromium, 390 px): após 5 falhas a senha **correta** recebe 429, sem rolagem horizontal, ordem de foco correta.
**CI no GitHub (PR #3, PostgreSQL 17):** testes e varredura de segredos verdes.
**Não verificado:** contraste e leitor de tela; concorrência no limite de login.

### Ainda NÃO existe (restante da Fase 4)
- Recuperação segura de senha por e-mail (depende de escolher o provedor e configurar `MAILERS`); MFA para perfis administrativos.
- Content Security Policy; limite de requisições nos demais endpoints.
- Vínculos de aluno e responsável (Fase 5, por estudante).

### Limitações conhecidas
- **Limite por IP atrás de proxy:** usa só `REMOTE_ADDR`. Atrás de um proxy reverso todos os usuários teriam o mesmo IP e 20 falhas de qualquer pessoa bloqueariam o login de todos. Em produção é preciso configurar proxy confiável e IP real **antes** de ligar este limite (Fase 10), ou aumentar `LOGIN_MAX_FALHAS_IP`.
- A contagem de falhas não é atômica: requisições paralelas podem passar do limite por pouco.
- Um atacante pode bloquear temporariamente a conta de outra pessoa (limitado à janela de 15 min).
- Não há aviso por e-mail nem desbloqueio manual; o bloqueio expira sozinho.
- A regra "escola da mesma rede" do `Vinculo` é verificada em `save()`/`clean()`, não no banco: `bulk_create` a contorna. Um gatilho no PostgreSQL pode fechar isso.
- O gatilho de auditoria não bloqueia `TRUNCATE` nem impede o dono do banco de removê-lo; a garantia completa exige papel de banco sem UPDATE/DELETE (Fase 10).
- Os endpoints da primeira fatia não têm limite de requisições.
- `Dockerfile` e `docker-compose.yml` continuam não executados (sem daemon Docker na sessão).

## Pendências herdadas do projeto antigo (Fase 1)
Continuam abertas e afetam quem usa o sistema antigo: trocar `SECRET_KEY` e par VAPID, tornar o repositório antigo privado (ainda público em 23/11/2026), e corrigir três rotas sem login.
