# Avaliação de maturidade (skill §25)

Data: 10/12/2026 · Base: `main` no commit do PR #77 · Escala 0–5 (0 inexistente, 3 funcional e testado no que foi medido, 5 comprovado em produção).
Cada nota vale apenas pelas evidências abaixo. **Nenhuma nota é 5**: nada foi comprovado em produção real.
Legenda: **C**onfirmado (executado/medido nesta base) · **P**rovável · **NV** não verificado · **Pend** pendente.

| Dimensão | Nota | Justificativa resumida |
|---|---|---|
| Segurança | 4,0 | Ver abaixo |
| Arquitetura | 4,0 | Monólito modular, 14 apps com dependência em uma direção |
| Qualidade de código | 3,5 | ruff, bandit, mutações pontuais; sem cobertura medida em % |
| UX/UI | 2,5 | Telas funcionais e simples; sem teste com usuários nem leitor de tela |
| Desempenho | 3,0 | Medido com 478 mil frequências; sem carga concorrente real |
| Testes | 4,0 | 1.760 testes em PostgreSQL; IDOR, CSRF, XSS, concorrência |
| Documentação | 3,5 | Docs por tema atualizados; STATUS_GERAL/ROADMAP tinham ficado defasados |
| Prontidão para produção | 2,5 | Código e CI prontos; infraestrutura real não provisionada |

## Segurança — 4,0
- **C**: autorização por vínculo (404 fora do escopo, 403 papel insuficiente), 112 verificações IDOR/BOLA em lote; 127 casos web (CSRF, XSS, CSP sem inline, cookies, sessão, MFA); MFA TOTP fail-closed; auditoria append-only (gatilho no PostgreSQL); limite de tentativas; OAuth com PKCE; `bandit -ll` e `pip-audit` no CI; varredura de segredos no CI; ADMIN_URL padrão recusado em produção; backup cifrado (age) obrigatório.
- **C**: bug real de concorrência encontrado e corrigido (refresh simultâneo → 500).
- **NV**: teste de intrusão externo; comportamento atrás do proxy real; Redis real com TLS; rotação de chaves em operação.
- **Pend**: proteção de branch da `main` (sessão sem permissão; passos em `PROTECAO_MAIN.md`); ressalva: com Redis fora do ar, limites da API/OAuth ficam desligados (fail-open, com log de erro).

## Arquitetura — 4,0
- **C**: ~13 mil linhas em `apps/`, services/selectors, constraints no banco, transações e locks nas operações críticas; RH/Merenda só por interfaces e mocks, sem FK nem importação; HUB fora do repositório; ADRs em `docs/architecture/`.
- **NV**: interfaces RH/Merenda contra sistemas reais (não existem APIs); `docker-compose.yml` de desenvolvimento nunca executado.

## Qualidade — 3,5
- **C**: ruff (E,F,I,B,UP,S,DJ), bandit, `makemigrations --check`, `check --deploy` em CI; testes de mutação manual por PR (~90 mutações; sobreviventes reais viraram testes).
- **Não medido**: cobertura percentual; mutação não está no CI.

## UX/UI — 2,5
- **C**: telas por perfil (gestão, professor, responsável, IA), sem JS inline, teste em Chromium a 390 px na tela de login.
- **NV/Pend**: WCAG 2.2 AA (contraste, leitor de tela), teste mobile real, teste com professores, design system formal, ambiente do aluno (depende de decisão sobre contas).

## Desempenho — 3,0
- **C**: 13–86 ms por tela/API com 2.400 matrículas e 478 mil frequências; EXPLAIN sem varredura sequencial em tabelas grandes; N+1 corrigidos com teste de número constante de consultas.
- **NV**: carga concorrente, banco maior, rede e Redis reais.

## Testes — 4,0
- **C**: 1.760 passando em PostgreSQL 16 local e CI em PostgreSQL 17 (jobs `testes`, `segredos`, `imagem` verdes). Cobrem unidade, integração, API, segurança, concorrência, backup/restauração real.
- **NV**: escrita HTTP concorrente em lote, carga, testes de interface automatizados (navegador), leitor de tela.

## Documentação — 3,5
- **C**: `PRODUCAO`, `IMPLANTACAO`, `SEGURANCA`, `DESEMPENHO`, `PROTECAO_MAIN`, OpenAPI v1 validada, OAuth, ADRs, CHANGELOG.
- **Pend**: guia de usuário não revisado por pessoas; `STATUS_GERAL`/`ROADMAP` com blocos antigos.

## Prontidão para produção — 2,5
- **C**: imagem Docker construída e executada no CI (non-root, gunicorn, migrate, saúde); simulação local com PostgreSQL; logs JSON; backup restaurado numa base temporária com comparação por tabela (55 tabelas); rotina agendável.
- **Pend (infraestrutura/pessoas)**: PostgreSQL e Redis reais; unidades systemd instaladas; chave privada age guardada fora do servidor e cópia externa dos backups; RTO real medido (alvo 4 h, **não medido**); alerta de "Cache indisponível"; proteção da `main`; ADMIN_URL definido; monitoramento externo.

## Definição de sucesso (§26) — situação
| Critério | Situação |
|---|---|
| Repositório independente, HUB fora | Confirmado |
| RH/Merenda desacoplados | Confirmado (interfaces + mocks; sem API externa real) |
| APIs documentadas | Confirmado (OpenAPI); API do aluno **pendente** (decisão sobre contas) |
| Núcleo acadêmico íntegro, permissões testadas | Confirmado; histórico/transferência entre escolas **adiados** por decisão |
| Interface responsiva e acessível | **Parcial/NV** |
| Concorrência | Confirmado nas operações críticas; carga real NV |
| Backup e restauração comprovados | Confirmado em ambiente local; em produção **Pend** |
| Ambiente de produção seguro | **Pend** (infra) |
| Sem vulnerabilidade crítica/alta conhecida | Nenhuma conhecida; ausência de achado não é prova de segurança |

**Conclusão**: o código está em condição de homologação. Não declaro "pronto para produção" até fechar a lista Pend de infraestrutura e acessibilidade.
