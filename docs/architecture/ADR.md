# Architecture Decision Records

Estado: **propostos**, aguardando aprovação do responsável pelo projeto. Cada ADR vira arquivo próprio quando for revisado.

| ADR | Decisão | Alternativa descartada |
|---|---|---|
| 001 | Monólito modular Django | Microsserviços: custo operacional sem necessidade comprovada |
| 002 | PostgreSQL em produção e nos testes de concorrência | SQLite: não reproduz concorrência nem índices parciais |
| 003 | Um banco, isolamento lógico por rede e escola | Um banco por escola: operação cara para redes grandes |
| 004 | Sessão na web; token de curta duração via OAuth 2.0/OIDC para apps (biblioteca a avaliar) | Token fixo de longa duração |
| 005 | Auditoria append-only para notas, frequência, matrículas e permissões | Registro opcional por módulo |
| 006 | Pessoa e escola no domínio escolar; RH apenas por API | FK para modelos do RH, como no sistema antigo |
| 007 | Migrations versionadas desde o primeiro commit | `migrations/` no `.gitignore`, como no sistema antigo |
| 008 | Segredos só por ambiente; falha ao iniciar se ausentes | Valor padrão no código |
| 009 | IA com revisão humana e sem dados pessoais de alunos em serviços externos sem base legal | Chamada direta e livre a provedores |
| 010 | API v1: DRF + drf-spectacular, OAuth2 Authorization Code + PKCE, autorização reaproveitada do portal (detalhes em `ADR-010-api-v1.md`) | Views puras com serialização manual |
| 011 | Diretriz executiva aprovada (IA OpenAI agnóstica, contas de aluno, planejamento/comunicados, etapas configuráveis, métricas de aprendizagem) — `ADR-011-diretriz-executiva.md` | Reabrir decisões já aprovadas |

**Pendente de confirmação:** ADR 003 assume várias redes por instalação.
