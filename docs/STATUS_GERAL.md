# Status geral

Atualizado em 22/11/2026.

## Fase atual: 3 — Criação do novo repositório

**Entregue**
- Estrutura do projeto Django com settings separados por ambiente (`dev`, `test`, `prod`).
- Segredos exclusivamente por variável de ambiente; produção falha ao iniciar sem `SECRET_KEY` e `ALLOWED_HOSTS`.
- Endpoints de saúde `/saude/` e `/saude/pronto/` (este verifica o banco).
- Docker Compose com PostgreSQL, Dockerfile com usuário não-root.
- CI: lint, formatação, `check`, migrations em dia, testes em PostgreSQL, `check --deploy`, auditoria de dependências, varredura de segredos.
- Documentação base e ADRs propostos.

**Verificado nesta sessão** (PostgreSQL 16 local, Python 3.13, Django 6.1.3): `ruff check`, `ruff format --check`, `manage.py check`, `makemigrations --check`, 9 testes passando, `check --deploy` sem pendências.

**Não verificado**
- O `Dockerfile` e o `docker-compose.yml` não foram executados (sem daemon Docker nesta sessão).
- O workflow de CI não rodou ainda no GitHub; só seus comandos foram executados localmente.
- Não foi testado contra PostgreSQL 17, versão usada no CI e no Compose.

## Próxima fase

Fase 4 — Núcleo e segurança: `identidade`, `instituicoes`, `auditoria`. Ver `ROADMAP.md`.

## Pendências herdadas do projeto antigo (Fase 1)

Não são deste repositório, mas continuam abertas e afetam quem usa o sistema antigo: troca da `SECRET_KEY` e do par VAPID, repositório antigo tornado privado e correção de três rotas sem login.
