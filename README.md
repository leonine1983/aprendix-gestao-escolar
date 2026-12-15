# Aprendix — Gestão Escolar

Plataforma de gestão escolar (monólito modular Django + PostgreSQL). Este repositório é **independente** do projeto antigo `aprendix`, parte de uma base de dados limpa e contém exclusivamente gestão escolar. RH e Merenda Escolar são sistemas separados e se integram por API.

**Estado:** Fase 11 em andamento (Fases 1 a 9 essencialmente concluídas; Fase 10, de produção, em andamento). Núcleo acadêmico, avaliação configurável, telas por perfil, API v1 com OAuth, indicadores, Aprendix IA, comunicados e planejamento já existem. Situação detalhada em `docs/STATUS_GERAL.md` e `docs/AVALIACAO_MATURIDADE.md`.

## Desenvolvimento local

```bash
cp .env.example .env          # preencha DB_PASSWORD; SECRET_KEY é gerada em dev se vazia
docker compose up --build     # PostgreSQL + servidor em http://127.0.0.1:8000/saude/
```

Sem Docker (precisa de PostgreSQL; as variáveis `DB_*` vêm do `.env`, lido automaticamente em desenvolvimento):

```powershell
# Windows (PowerShell)
Copy-Item .env.example .env   # edite DB_PASSWORD e confirme DB_HOST=127.0.0.1
python -m venv venv; .\venv\Scripts\Activate.ps1
pip install -r requirements/dev.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```


```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements/dev.txt
python manage.py check
pytest
```

Os testes usam SQLite em memória por padrão e PostgreSQL quando `DB_HOST` está definido (como no CI). Testes de concorrência e de índices parciais só valem em PostgreSQL.

## Regras do projeto

- **Segredos só por variável de ambiente.** Nunca no código, em fixtures ou em logs. Em produção, a aplicação não inicia sem `SECRET_KEY` e `ALLOWED_HOSTS`.
- **Nenhum dado real** de alunos em testes, fixtures ou demonstrações.
- **Migrations sempre versionadas.**
- **Trabalho em branches e Pull Requests**; a `main` recebe só alterações revisadas e com CI verde.

## Documentação

`docs/` contém status, roadmap, arquitetura, decisões, segurança, integrações e a auditoria do projeto antigo.
