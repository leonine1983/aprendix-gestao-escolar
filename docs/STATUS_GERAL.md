# Status geral

Atualizado em 23/11/2026.

## Fase atual: 4 — Núcleo e segurança (parcial)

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

### Ainda NÃO existe (restante da Fase 4)
- Tela de login e logout; **limite de tentativas** de login; recuperação segura de senha; MFA para perfis administrativos; e-mail (API `MAILERS`).
- Content Security Policy.
- Vínculos de aluno e responsável (Fase 5, por estudante).

### Limitações conhecidas
- A regra "escola da mesma rede" do `Vinculo` é verificada em `save()`/`clean()`, não no banco: `bulk_create` a contorna. Um gatilho no PostgreSQL pode fechar isso.
- O gatilho de auditoria não bloqueia `TRUNCATE` nem impede o dono do banco de removê-lo; a garantia completa exige papel de banco sem UPDATE/DELETE (Fase 10).
- Os endpoints da primeira fatia não têm limite de requisições.
- `Dockerfile` e `docker-compose.yml` continuam não executados (sem daemon Docker na sessão).

## Pendências herdadas do projeto antigo (Fase 1)
Continuam abertas e afetam quem usa o sistema antigo: trocar `SECRET_KEY` e par VAPID, tornar o repositório antigo privado (ainda público em 23/11/2026), e corrigir três rotas sem login.
