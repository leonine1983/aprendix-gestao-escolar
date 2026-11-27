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
| `AUTH_USER_MODEL` próprio desde a primeira migration | Trocar depois é muito custoso; login por e-mail |
| E-mail em minúsculas + `unique=True` + restrição `Lower()` | Django exige `unique=True` no campo de login; a restrição cobre escrita que não passa por `save()` |
| Matrícula com **uma** situação (ativa/transferida/cancelada/concluída) e restrições no banco: uma ativa por estudante e ano letivo; fim coerente com a situação. Vagas contadas por consulta sob `select_for_update` na turma | O sistema antigo usava vários booleanos contraditórios, contava vagas por signal (corrida) e não impedia matrícula ativa duplicada no ano |
| Estudante com dados mínimos; auditoria identifica por id, sem nome | LGPD: dados de crianças e adolescentes. CPF, filiação, endereço, saúde etc. só entram com finalidade e proteção definidas |
| Matrícula, turma e estudante só se alteram por serviços (sem admin) | O admin ignoraria autorização por escopo e auditoria |
| Frequência por aula (turma-disciplina, data, número) e por matrícula; professor só lança nas disciplinas atribuídas a ele **e** com vínculo vigente de professor na escola; administração da escola lança em todas | Ser atribuído na grade sem vínculo vigente não basta (vínculo vencido corta o acesso); professor de outra disciplina da mesma turma não lança |
| Lançamento de frequência é tudo-ou-nada, só para matrículas da turma vigentes na data, dentro do ano letivo e nunca no futuro | Impede lançamento em lote com um item de outra turma e datas inválidas |
| Dia letivo = segunda a sexta, exceto feriado/recesso; "dia letivo extra" reabre fim de semana e vence feriado; eventos por rede ou por escola | Cobre sábado letivo e recessos locais sem cadastrar todos os dias do ano |
| Professor só é atribuído à grade por gestor/admin e com vínculo vigente de professor na escola da turma | Fecha a brecha de atribuir quem não pertence à escola |
| Avaliação: média simples dos períodos com nota; mínimo 5,0; recuperação substitui a média se maior; conselho NÃO altera a média (só o resultado, gestor/admin, justificativa 10–500 caracteres, uma vez por disciplina e só se não aprovado por nota); reprovação por faltas >= 25% por disciplina (decisões do responsável, 24/11/2026) | Corrige o sistema antigo (conselho fixava média em 5,0 por GET; faltas marcavam todas as disciplinas; recuperação não entrava no cálculo) |
| Regras de avaliação como funções puras em `avaliacao/regras.py`, sem signals; resultado calculado sob demanda, não persistido | Testáveis por tabela de casos; sem divergência entre tabelas. Persistir o resultado final do ano ficará para o fechamento do ano (decisão pendente) |
| Hipóteses não confirmadas: falta justificada não conta; 1 falta = 1 hora-aula da carga horária; faltas prevalecem sobre recuperação e conselho | Isoladas em `regras.py`; mudar é pontual |
| Responsável é uma entidade própria (`Responsavel`) com vínculo temporal ao estudante; a conta de acesso é opcional e associada à parte, só por gestor/admin; conta de responsável não pode ser superusuária, staff nem ter vínculo escolar | Responsável não é papel de `Vinculo` (que dá escopo de escola): acesso dele é por estudante, nunca por escola. Evita misturar perfis e escalar privilégio |
| MFA TOTP com django-otp (mantida, com TOTP/códigos estáticos prontos) e QR com segno, em vez de implementação própria | Throttling, anti-replay e comparação em tempo constante já existem e são testados; criptografia própria é fonte clássica de erro. Regras de "quem exige MFA" ficam registradas (`identidade` não importa `instituicoes`) e a política falha fechada |
| Superusuário ativo acessa qualquer escola, com acesso privilegiado auditado (decisão do responsável, 23/11/2026; **substitui** a decisão anterior de negar acesso) | Alguém precisa resolver problemas em qualquer escola. Contrapartida: toda consulta e alteração privilegiada é gravada, e MFA vira requisito. `is_staff` sozinho não concede acesso |
| PRs empilhados integrados de baixo para cima, com commits de merge | Preserva o histórico e a ordem; squash quebraria a base dos PRs seguintes |
| Teste exige PostgreSQL em UTF-8 | Nomes brasileiros têm acento; banco em outra codificação quebra com dados reais |
| 404 fora do escopo, 403 só com vínculo e papel insuficiente | Não revelar a existência de escolas de outros |
| `Vinculo.rede` redundante com `escola.rede` | Admin de rede não tem escola; invariante verificada em `save()` (não no banco) |
| Auditoria sem ForeignKey para usuário | O registro precisa sobreviver à conta; guarda id e e-mail |
| Gatilho de auditoria sem bloquear TRUNCATE | O Django usa TRUNCATE para limpar o banco nos testes |
| Migrations fora do lint | Código gerado |
| Sem `%` no SQL de migrations | O driver o trata como parâmetro, mesmo em comentário |
| Limite de login em tabela própria, não no cache | O cache padrão é por processo; com vários workers o limite não seria compartilhado |
| Bloqueio igual para e-mails inexistentes | O limite não pode revelar quais contas existem |
| Bloqueado = 429 sem verificar senha | Acertar a senha durante o bloqueio não ajuda o atacante |
| Sem dependência externa para o limite (django-axes etc.) | Regra pequena e testada; menos superfície; reavaliar se as regras crescerem |
| `auditoria` antes de `identidade` na ordem de módulos | `identidade` passou a registrar login na auditoria |
| `ADMIN_URL` configurável | Reduz ruído de varredura automática; não é controle de segurança por si só |

## Períodos letivos configuráveis (etapa A)
- Somente o administrador da rede configura períodos; gestor de escola não, porque o calendário vale para toda a rede.
- Trocar a configuração é proibido quando há notas; com notas, só as datas operacionais (prazo, recuperação, fechamento) podem mudar. Motivo: notas dependem do período e alterá-lo mudaria o histórico.
- Coordenador pedagógico é papel administrativo (exige MFA) sem permissão de lançamento por padrão.

## Modelos de avaliação (etapa B)
- Imutável a partir da publicação (e não só após a primeira nota): mais simples de provar e nunca altera histórico. Mudança = nova versão; publicar a nova marca a anterior como substituída.
- Fórmulas são enumeradas e testadas no código; não há expressões livres (segurança). A etapa B cobre estrutura e critérios; as fórmulas de resultado vêm na etapa D.
- Dependência é só configuração nesta etapa (habilitada + máximo). O acompanhamento nas duas turmas fica para depois, como o usuário pediu.
- Chave do coordenador só afeta nota/recuperação; frequência continua sem ele.

## Lançamento por critério (etapa C)
- `Nota` continua sendo o valor consolidado do período, agora derivado. Uma única fonte da verdade: com modelo de nota numérica aplicável, o lançamento direto é bloqueado.
- A avaliação guarda o critério (e assim a versão do modelo); publicar versão nova não altera o que já foi lançado, e um período não mistura versões.
- O saldo de pontos por critério é protegido por trava na linha da disciplina da turma (`select_for_update`), provado por teste de corrida em PostgreSQL.

## Regras de resultado (etapa D)
- A regra pertence ao modelo e congela com ele; mudar regra = nova versão. Sem modelo aplicável vale o padrão confirmado em 24/11/2026 (`Parametros()`).
- Ponderada: pesos inteiros 1 a 100, um por período do ano; publicar confere a quantidade com os períodos configurados. Períodos sem nota saem do cálculo e seus pesos também.
- Dependência é decidida no nível do ano, com a chave e o máximo da rede (`ConfiguracaoAvaliacao`) e a marca `permite_dependencia` da disciplina. O acompanhamento nas duas turmas do ano seguinte segue adiado.
- A explicação do cálculo é uma lista de passos estruturados (não texto), para boletim e tutorial futuros.

## Fechamento e resultado final (etapa E)
- Fechamento é por turma e período (não por disciplina): a conferência é feita pela gestão sobre a turma inteira. Sem registro = aberto.
- Período fechado bloqueia também a gestão; para corrigir é preciso reabrir, com justificativa e auditoria. Prazo vencido é mais brando: a gestão ainda lança.
- O ano só fecha com todos os períodos fechados e sem disciplina incompleta (lista só ids). Evadido nunca é presumido: a gestão declara.
- `ResultadoFinal` é gravado (não recalculado) para o histórico não mudar se regras mudarem; só a reabertura remove.

## Educação Infantil e pareceres (etapa F)
- "Turma de parecer" = modelo aplicável à turma (sem disciplina) com modalidade parecer; não há campo novo na turma.
- Educação Infantil não retém: `fechar_ano` grava `aprovado` com explicação `educacao_infantil_sem_retencao`. Hipótese não confirmada pelo usuário; fácil de ajustar.
- Um registro por (matrícula, período, geral/disciplina) para parecer; um por campo para desenvolvimento; habilidades admitem vários descritores. Texto igual ao atual não gera auditoria.
