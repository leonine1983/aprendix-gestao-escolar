> **Atualização 15/12/2026**: Fase 11 em andamento. Fases 1 a 9 essencialmente concluídas e Fase 10 (produção) em andamento; infraestrutura real ainda pendente (ver [AVALIACAO_MATURIDADE.md](AVALIACAO_MATURIDADE.md)). Última contagem registrada no CHANGELOG: 2.030 testes em PostgreSQL (PR #94); o PR #95 acrescentou 23 em `tests/test_inicio.py`.
>
> **Entregue na Fase 11** (detalhes no [CHANGELOG](CHANGELOG.md)): contas de aluno com ativação por link de uso único e tela "Meu boletim"; API `/api/v1/aluno/`; provedor Gemini para o Aprendix IA com travas de produção e painel da plataforma; comunicados com versões e confirmação de leitura; planos de aula com versões e rascunho privado; API v1 de comunicados e planos; página inicial pública; design system v1 com login e painel por perfil.
>
> **Pendências conhecidas**: proteção de branch da `main` (exige administrador, ver [PROTECAO_MAIN.md](PROTECAO_MAIN.md)); infraestrutura de produção (PostgreSQL e Redis reais, chave `age` fora do servidor, RTO medido, monitoramento); acessibilidade com leitor de tela real; planejamento sem vínculo com calendário e avaliações; indicadores de distorção idade-série e evolução de aprendizagem (dependem de decisão).

# Status geral

> **Atualização 10/12/2026**: Fases 1–9 essencialmente concluídas e Fase 10 em andamento (CI/CD, imagem Docker, logs, Redis, backup cifrado). 1.760 testes em PostgreSQL, CI verde. Situação atual e notas: [AVALIACAO_MATURIDADE.md](AVALIACAO_MATURIDADE.md). O texto abaixo é histórico (23/11/2026).

Atualizado em 23/11/2026.

## Fase atual: 4 — Núcleo e segurança (parcial)

**Integrados na `main` em 23/11/2026** (de baixo para cima, commits de merge, CI verde em cada um e na própria `main`): #1 (Fase 3), #2 (Fase 4, 1ª fatia) e #3 (Fase 4, 2ª fatia, login). Siga o mesmo fluxo daqui em diante: branch, PR, CI verde, merge.

**Em andamento:** acesso auditado de superusuário (branch `fase-4/superusuario-auditado`), que **substitui** a regra da 1ª fatia descrita abaixo.

**Recomendação pendente:** ligar proteção de branch na `main` (CI obrigatório e revisão). Hoje ela não tem proteção.

### Entregue na primeira fatia da Fase 4
- `identidade`: usuário customizado com login por e-mail (gravado em minúsculas, único sem diferenciar caixa, restrição também no banco), senha sempre com hash, conta sem senha utilizável por padrão.
- `instituicoes`: `Rede`, `Escola`, `Vinculo` (papel + escopo + vigência), com restrições no banco (papel coerente com o escopo, fim >= início, um vínculo ativo por usuário/papel/escopo, INEP único na rede).
- Camada única de políticas (`policies.py`): sem vínculo vigente não há acesso (exceto superusuário, ver abaixo); fora do escopo = 404 (indistinguível de id inexistente); com vínculo e papel insuficiente = 403.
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

### Acesso de superusuário, auditado (decisão do responsável, 23/11/2026)
Decisão: o superusuário precisa poder resolver problemas em qualquer escola. Isso **substitui** a regra anterior (superusuário sem acesso).
- Superusuário **ativo** vê e altera qualquer escola de qualquer rede; tem todos os papéis.
- Todo acesso que só existe por ser superusuário é **privilegiado** e vai para a auditoria com `acesso_privilegiado: true` (consulta de uma escola e alteração, esta com antes/depois). Se ele também tem vínculo comum na escola, o acesso nessa escola não é privilegiado.
- `is_staff` sozinho não dá acesso a dados escolares; superusuário inativo ou com o status revogado perde o acesso na hora.
- A listagem de escolas (nomes) não é auditada por ser de baixa sensibilidade; quando existirem dados de estudantes (Fase 5), toda leitura privilegiada será auditada.
- **Risco aceito e a tratar:** uma conta de superusuário comprometida enxerga tudo. **MFA agora é exigido (3ª fatia); falta limitar o número de superusuários antes da produção; o reset de MFA existe como comando de servidor.**

**Verificado:** 112 testes em PostgreSQL 16 em UTF-8; teste de mutação manual com 5 sabotagens (auditoria privilegiada desligada, `is_staff` concedendo acesso, superusuário inativo valendo, vínculo comum tratado como privilegiado, alteração sem marca), todas detectadas (4, 2, 1, 1 e 1 falhas). Novo teste garante que o banco PostgreSQL usa UTF-8.

### Ainda NÃO existe (restante da Fase 4)
- Recuperação segura de senha por e-mail (depende de escolher o provedor e configurar `MAILERS`); geração de novos códigos de recuperação.
- Limite de requisições nos demais endpoints (CSP já existe; falta verificar o admin em navegador).
- Vínculos de aluno e responsável (Fase 5, por estudante).

### Limitações conhecidas
- **Limite por IP atrás de proxy:** usa só `REMOTE_ADDR`. Atrás de um proxy reverso todos os usuários teriam o mesmo IP e 20 falhas de qualquer pessoa bloqueariam o login de todos. Em produção é preciso configurar `PROXIES_CONFIAVEIS` (implementado na Fase 10; ver docs/PRODUCAO.md) **antes** de ligar este limite, ou aumentar `LOGIN_MAX_FALHAS_IP`.
- A contagem de falhas não é atômica: requisições paralelas podem passar do limite por pouco.
- Um atacante pode bloquear temporariamente a conta de outra pessoa (limitado à janela de 15 min).
- Não há aviso por e-mail nem desbloqueio manual; o bloqueio expira sozinho.
- A regra "escola da mesma rede" do `Vinculo` é verificada em `save()`/`clean()`, não no banco: `bulk_create` a contorna. Um gatilho no PostgreSQL pode fechar isso.
- O gatilho de auditoria não bloqueia `TRUNCATE` nem impede o dono do banco de removê-lo; a garantia completa exige papel de banco sem UPDATE/DELETE (Fase 10).
- Os endpoints da primeira fatia não têm limite de requisições.
- `Dockerfile` e `docker-compose.yml` continuam não executados (sem daemon Docker na sessão).

## Pendências herdadas do projeto antigo (Fase 1)
Continuam abertas e afetam quem usa o sistema antigo: trocar `SECRET_KEY` e par VAPID, corrigir três rotas sem login. O repositório antigo **já está privado** (verificado em 23/11/2026), mas isso não desfaz exposições anteriores: a `SECRET_KEY` e o par VAPID continuam a ser tratados como comprometidos até a troca, que não consigo verificar daqui.

## Fase 5 — primeira fatia (24/11/2026)

Implementado e testado: `estrutura_academica` (AnoLetivo, Etapa, Turma), `estudantes` (dados mínimos), `matriculas` (situação única; `matricular` e `encerrar_matricula` como serviços com autorização, auditoria e proteção contra concorrência). 218 testes em PostgreSQL.

Ainda **não** existe: disciplinas e grade curricular, calendário, frequência, avaliação e notas (exige extrair antes as regras de cálculo do sistema antigo), histórico, transferência entre escolas, responsáveis, endpoints/telas. Auditoria de leitura de dados de estudantes fica para quando houver telas.

## Fase 5 — segunda fatia (24/11/2026)

Implementado e testado: `Disciplina`, `TurmaDisciplina` (grade com professor), `frequencia` (Aula, Frequencia) e o serviço `registrar_frequencia`. 268 testes em PostgreSQL.

Pendente: serviço para atribuir professor à grade (com validação de vínculo), calendário letivo (dias letivos, feriados), política de prazo para corrigir frequência, limite de faltas e relatórios, avaliação/notas (aguarda as regras de cálculo), histórico.

## Fase 5 — terceira fatia (24/11/2026)

Implementado e testado: calendário letivo (`EventoCalendario`, `e_dia_letivo`), serviços `atribuir_professor` e `criar_evento`, frequência recusando dias não letivos. 286 testes em PostgreSQL. Eventos só da escola (sem eventos de rede criados por serviço: a rede inteira hoje só por banco).

Pendente: avaliação/notas (aguarda regras de cálculo), histórico, transferência entre escolas, responsáveis, prazo para corrigir frequência, limite de faltas, endpoints/telas.

## Fase 5 — quarta fatia (25/11/2026)

Implementado e testado: `PeriodoLetivo`, `Nota`, `NotaRecuperacao`, `DecisaoConselho`, regras puras (`avaliacao/regras.py`) e serviços `lancar_nota`, `lancar_recuperacao`, `decidir_conselho`, `calcular_resultado`, `resultado_da_matricula`. 362 testes em PostgreSQL.

Pendente (decisões do responsável): períodos oficiais da rede, pesos/composição da nota do período, estados finais do ano e fechamento, parecer descritivo (educação infantil), falta justificada e unidade da carga horária. Técnico: fechamento de período e prazo de correção, persistência do resultado final, boletim/histórico, endpoints/telas.

## Fase 5 — quinta fatia (25/11/2026)

Implementado e testado: `Responsavel`, `VinculoResponsavel`, serviços `vincular_responsavel`, `encerrar_vinculo`, `associar_conta` e política `estudantes_do_responsavel`. 388 testes em PostgreSQL.

Pendente: portal/endpoint do responsável (usar sempre a política e auditar leitura), convite e ativação de conta, reaproveitar responsável entre irmãos, restrição judicial de acesso, transferência entre escolas, histórico/boletim, parecer descritivo, decisões de avaliação pendentes com o responsável do projeto.

## Avaliação configurável
Etapas A a E implementadas e testadas (671 testes em PostgreSQL): períodos, coordenador, chaves da rede, escalas, modelos versionados, lançamento por critério, regras de resultado com explicação, fechamento de período/ano, prazo e resultado final persistido. Etapa F (parecer descritivo, desenvolvimento por campos de experiência, conceitos e habilidades) implementada (710 testes em PostgreSQL). Próxima: etapa G (dados do boletim/relatórios).
