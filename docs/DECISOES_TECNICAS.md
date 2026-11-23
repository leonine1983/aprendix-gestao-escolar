# Decisões técnicas

Os ADRs completos estão em `architecture/ADR.md`. Este arquivo registra decisões menores e o motivo.

| Decisão | Motivo |
|---|---|
| Django 6.1 e Python 3.13, dependências com versão fixa | Reprodutibilidade; o projeto antigo não fixava versões |
| Settings sem valor padrão para segredos | Achado da Fase 1: `SECRET_KEY` fixa no código antigo |
| `dev` gera `SECRET_KEY` aleatória se não informada | Conveniência local sem segredo no repositório; sessões não sobrevivem a reinícios |
| Banco por variáveis `DB_*` sem biblioteca extra | Menos dependências; falha clara se faltar algo |
| Testes em SQLite por padrão, PostgreSQL com `DB_HOST` | Rapidez local; CI sempre usa PostgreSQL |
| Sem configuração de e-mail nesta fase | `EMAIL_*` está obsoleto no Django 6.1 (`MAILERS`); configurar junto da identidade, na Fase 4 |
| `SameSite=Lax` nos cookies | `Strict` quebra fluxos legítimos de login vindos de links externos |
| `ADMIN_URL` configurável | Reduz ruído de varredura automática; não é controle de segurança por si só |
