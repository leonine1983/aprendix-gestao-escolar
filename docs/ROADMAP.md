# Roadmap

| Fase | Foco | Estado |
|---|---|---|
| 1 | Descoberta e diagnóstico do projeto antigo | Concluída (análise estática; falta executar o sistema antigo para UX e desempenho) |
| 2 | Arquitetura, modelo de dados, ADRs, contratos | Proposta pronta; aguardando revisão |
| 3 | Criação do novo repositório | Em revisão (PR #1) |
| 4 | Núcleo e segurança: identidade, instituições, auditoria | **Em andamento**: 1ª fatia (usuário, vínculos, políticas, auditoria) e 2ª (login com limite de tentativas) prontas, em PR; 3ª (MFA TOTP), 4ª (CSP e reset de MFA) prontas; faltam recuperação de senha e limite de requisições |
| 5 | Núcleo acadêmico: estudantes, matrículas, turmas, frequência, avaliação, histórico | **Em andamento**: 1ª fatia (estrutura, estudantes, matrículas) 2ª (disciplinas/grade, frequência) 3ª (calendário letivo, atribuição de professor) 4ª (avaliação, notas, recuperação, conselho) e 5ª (responsáveis) prontas; faltam histórico/boletim, parecer descritivo, transferência entre escolas, transferência entre escolas |
| 6 | Ambientes: gestão, professor, aluno, responsável | — |
| 7 | APIs v1 e integrações RH/Merenda | **Em andamento**: ADR 010 (proposto), infraestrutura da API, OAuth/PKCE (com limite de tentativas e revogação de aplicativos) prontos; API professor (frequência, notas, avaliações por critério, recuperação, conselho, parecer, desenvolvimento, conceitos, calendário, pendências e planos de aula), API responsável (estudantes, boletim, frequência, calendário e comunicados) e API aluno (matrículas, boletim, frequência, calendário e comunicados) prontas; faltam notificações; interfaces RH/Merenda com mocks, disjuntor e contratos propostos prontas (sem API externa) |
| 8 | Diferenciais e IA | **Iniciada**: indicadores de gestão por escola e turma (matrículas ativas, ocupação, presença, aprovação, reprovação, abandono) com definição, fórmula, origem e período; IA: serviços, revisão humana, limite, telas e simulado prontos (falta provedor real); faltam distorção idade-série, evolução de aprendizagem (precisam de decisão), produtividade do professor |
| 9 | Testes, segurança, desempenho, concorrência | **Iniciada**: dados fictícios em escala (`semear_demo`), testes de consultas constantes e correção de N+1 (ver `docs/DESEMPENHO.md`); IDOR/BOLA em lote feito (112 verificações); concorrência entre operações diferentes testada (fechar×lançar, tokens); faltam tempo real sob carga, `EXPLAIN`/índices, pendências do professor |
| 10 | Produção: CI/CD, monitoramento, backup comprovado | **Em andamento**: CI (testes, segredos, bandit, imagem Docker), logs JSON/saúde, Redis, backup cifrado com restauração comprovada local, retenção e agendamento prontos; faltam itens de infraestrutura (ver `AVALIACAO_MATURIDADE.md`) |
| 11 | Contas de aluno, IA real, comunicação e planejamento | **Em andamento**: contas de aluno e ativação, Aprendix IA com Gemini e painel da plataforma, comunicados, planos de aula, API v1 de ambos e página inicial pública prontos; faltam vínculo dos planos com calendário e avaliações e compartilhamento com o aluno |

Uma fase só avança sem falhas críticas abertas na anterior.

## Fase 4 — escopo previsto

1. `identidade`: usuário e papéis, política de senha, limite de tentativas, MFA para perfis administrativos, recuperação segura de senha, e-mail (API `MAILERS` do Django 6.1).
2. `instituicoes`: rede, município, escola.
3. `auditoria`: trilha append-only.
4. Camada de políticas de acesso por escola/turma/papel.
5. Testes de segurança antes das telas: IDOR/BOLA, escalada de privilégio, sessão, CSRF.
6. Política de Content Security Policy (verificar suporte nativo do Django na versão fixada).

## Avaliação configurável (plano em docs/architecture/PLANO_AVALIACAO_CONFIGURAVEL.md)
- Etapa A (períodos configuráveis + papel coordenador): concluída (PR #14).
- Etapa B (modelo de avaliação, critérios, versionamento, chave do coordenador, dependência configurável, escalas por rede): concluída (PR #15).
- Etapa C (lançamento por critério/avaliação e cálculo do período): concluída (PR #16).
- Etapa D (fórmulas de resultado, recuperação, conselho, dependência configuráveis): concluída (PR #17).
- Etapa E (fechamento de período/ano, prazo, resultado final persistido, reabertura auditada): concluída, aguardando merge (PR #18).
- Etapa E: mesclada (PR #18). Etapa F: mesclada (PR #19).
- Etapa F (educação infantil, pareceres, conceitos/habilidades): concluída, mesclada (PR #19). Etapas G e H: pendentes.
