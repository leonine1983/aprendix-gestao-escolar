# Testes pendentes

## Existentes (Fase 3)
- Configuração de segurança de produção (falha sem segredos, cookies, HTTPS, HSTS).
- Regressão: nenhum segredo ou chave privada no código.
- Endpoints de saúde, incluindo verificação de banco.

## Existentes (Fase 4, primeira fatia)
- Identidade: e-mail único sem caixa (app e banco), login sem caixa, hash de senha, conta sem senha.
- Isolamento: IDOR/BOLA entre escolas e redes, superusuário sem acesso, vínculo desativado/encerrado/futuro, usuário inativo, escalada de papel, CSRF, JSON malformado, nome inválido, restrições de banco dos vínculos.
- Auditoria: sanitização, IP, imutabilidade no ORM e por SQL direto (PostgreSQL).

- Login: fluxo normal, bloqueio por e-mail e por IP, janela, reset por sucesso, enumeração de contas, `X-Forwarded-For` forjado, entradas hostis, redirect aberto, CSRF, logout, comando de limpeza.

- Superusuário: acesso total, auditoria de consulta e alteração privilegiadas, acesso comum não marcado, `is_staff` sem acesso, inativo e revogado sem acesso.

## A criar
- **MFA:** testar com aplicativo autenticador real e em navegador (fluxo, QR, acessibilidade); concorrência na confirmação do dispositivo.
- **Fase 4 (restante):** recuperação de senha; **concorrência no limite de login** (contagem não atômica) e **em `renomear_escola`** (duas alterações simultâneas); `bulk_create` de vínculo entre redes; limite de requisições; incluir o teste de mutação no CI ou em rotina periódica.
- **Fase 5:** regras de matrícula (inclusive concorrência: duas matrículas ativas simultâneas para o mesmo estudante e ano), frequência única por dia, notas dentro da faixa, rastreabilidade de alterações.
- **Fase 7:** testes de contrato das APIs e dos mocks de RH e Merenda; indisponibilidade de serviço externo.
- **Fase 9:** XSS, injeção, upload, rate limiting e carga real (restauração de backup: provada localmente, ver docs/PRODUCAO.md).

## Observação
Testes de concorrência e de índices parciais exigem PostgreSQL; o CI já o fornece.

## Etapa A (períodos configuráveis)
- Mutante equivalente: remover `fim > ano.fim` em `_validar_periodos` não é detectado porque `PeriodoLetivo.save()` repete a validação (defesa em profundidade).
- Pendente: tela de configuração de períodos (Fase 6) e verificação em navegador real.

## Etapa B (modelos de avaliação)
- Imutabilidade do modelo publicado é garantida em `save()`/`delete()` e nos serviços, não por gatilho no banco: `QuerySet.update` direto a contorna (só código interno usa).
- Uma versão publicada por escopo é garantida pelo serviço com trava no ano letivo; o banco só impede versão duplicada (constraint `nulls_distinct=False`, testada apenas em PostgreSQL; SQLite ignora).
- Testado de forma concorrente apenas a criação simultânea de versões; a publicação simultânea não tem teste de corrida.
- Ainda sem uso: notas não referenciam o modelo (etapa C), logo o congelamento "por uso" é por publicação.
- Pendente: tela de configuração (Fase 6); acompanhamento de aluno em dependência nas duas turmas (adiado por decisão do usuário).

## Etapa C (lançamento por critério)
- Mutantes equivalentes (defesa em profundidade, não detectáveis por comportamento): `min(nota, 10)` em `nota_do_periodo` (a soma já é limitada pelos critérios) e filtro de ano letivo na busca do período (`Avaliacao.save()` repete a regra).
- Prazo de lançamento do período ainda não é imposto; entra com o fechamento (etapa E).
- Modelos de conceito, habilidades e parecer ainda não têm lançamento (etapa F); nesses, o lançamento direto numérico segue permitido.
- Limite do nº de avaliações por critério não existe (só a soma de pontos).

## Etapa D (regras de resultado)
- Fórmula "soma de períodos" do plano NÃO foi implementada (nossas notas de período já estão em 0 a 10; somar exigiria escala própria). Pendente de decisão.
- Modo de recuperação "nota mínima" do plano não implementado (ambíguo); só nenhuma, substitui se maior e média das duas.
- Hipóteses não confirmadas: reprovação por faltas não admite dependência; disciplina sem notas deixa o ano incompleto; faltas prevalecem sobre recuperação e conselho; "evadido" não tem regra (matrícula cancelada devolve situação vazia).
- Resultado do ano ainda é calculado sob demanda; persistência e fechamento = etapa E.
- Mutante equivalente: `config.dependencia_habilitada` vs sempre ligado só difere com limite gravado e dependência desligada (o serviço zera o limite ao desligar); coberto por teste com gravação direta.

## Etapa E (fechamento)
- A trava por turma em `exigir_lancamento_aberto` NÃO é provada por teste: remover o `select_for_update` não quebra nenhum teste (a corrida é probabilística); a consistência atual vem da checagem dentro da transação.
- Estado "em conferência" do plano não implementado (só aberto e fechado).
- Prazo não vale para recuperação final nem para conselho; frequência não é travada pelo fechamento do período (pendente decidir regra de correção de frequência).
- Reabertura de ano apaga `ResultadoFinal` (histórico só na auditoria); avaliar tabela de histórico se houver exigência legal de guarda.
- Matrícula não muda de situação ao fechar o ano (continua "ativa"); definir conclusão/promoção para o histórico escolar.
- Nada disso tem tela (Fase 6).

## Etapa F
- Anos regidos por conceito/habilidade ainda não geram resultado final (`fechar_ano` aponta incompleto); definir regra de conversão com o usuário.
- Mutante vivo conhecido: trava de turma em `exigir_lancamento_aberto_turma` não provada por teste de concorrência de fechamento versus parecer.
- Sem telas (Fase 6); parecer não é imutável após fechamento além da trava de período.

## Etapa G
- Cálculo por matrícula e disciplina (consultas N+1): sem medição nem teste de volume; otimizar antes de turmas grandes.
- relatório de escola/rede, boletim em PDF e auditoria de leitura ficam para as telas (etapa H).
- Mutante equivalente: checagem de papel em `boletim_da_matricula` repete a de `registros_da_matricula`.

## Fase 6, fatia 1
- Sem teste em navegador real (contraste, leitor de tela, CSP renderizada, celular); verificação de acessibilidade é manual e pendente.
- Mutante equivalente: filtro de escopo em `turma` repete o de `turmas_da_equipe`.
- Telas de configuração, lançamento do professor e tutorial ainda não existem.

## Fase 6, fatia 2
- Frequência: sem teste em navegador real nem de usabilidade em celular; estudante sem escolha enviada é ignorado (o formulário vem com "presente" marcado).
- Faltam telas de nota/avaliação, parecer, configuração e tutorial.

## Fase 6, fatia 3
- Notas: sem tela de avaliações por critério, de recuperação, de conselho nem de parecer; sem apagar nota pela tela; sem teste em navegador real.

## Fase 6, fatia 4
- Parecer: sem tela de parecer por disciplina, conceitos/habilidades nem avaliação por critério; sem apagar registro; sem navegador real.

## Fase 6, fatia 5
- Conceitos/habilidades: um descritor por vez na tela; sem apagar lançamento; sem navegador real. Mutante equivalente: filtro por descritor vazio em habilidades.

## Fase 6, fatia 6
- Configuração: só as chaves da rede têm tela; períodos, escalas, modelos e regras ainda sem tela; sem navegador real.

## Fase 6, fatia 7
- Períodos personalizados (datas e nomes livres) ainda sem tela; escalas, modelos e regras sem tela; sem navegador real.

## Fase 6, fatia 8
- Escalas: mutantes equivalentes (checagem de escala da rede e do formato de linha repetem validações do serviço). Modelos e regras ainda sem tela.

## Fase 6, fatia 9
- Modelos: sem tela para editar critérios/regra de um rascunho já criado, escopo por escola/disciplina e personalização pela escola; regra nasce com o padrão. Sem navegador real. Lição: todo id vindo de formulário deve passar por conversão segura.

## Fase 6, fatia 10
- Sem tela de escopo por escola/disciplina nem personalização pela escola; sem simulador de cálculo (previsto no guia); sem navegador real.

## Fase 6, fatia 11
- Mutações mortas: remoção de `exigir_pode_lancar` nas duas telas novas. Não verificado: navegador real, N+1 na lista de avaliações (contagem de notas via `Count`), edição de avaliação existente (só criar/excluir).

## Fase 6, fatia 12
- Mutações mortas: remover a auditoria em cada perfil. Pendente: auditar leitura de `relatorio_da_turma`; sem política de retenção/consulta dos registros de leitura; volume de registros por leitura não medido.

## Fase 6, fatia 13
- Mutações mortas: autorização, rejeição de NaN/Infinity, uso da regra do modelo, piso zero. Não verificado: navegador real; passos exibidos em formato técnico (sem texto amigável); conselho não simulado; tutorial pendente.

## Fase 6, fatia 14
- Guia só em texto: sem imagens, animações ou PDF (previstos no plano). Conteúdo das lições não revisado pelo usuário; as lições de 'ainda não disponível' devem ser atualizadas quando existirem períodos personalizados, escopo por escola/disciplina e simulação do conselho. Não verificado em navegador real.

## Fase 6, fatia 15
- Mutações mortas: escola/disciplina ignoradas no POST; listas sem filtro de rede. Pendente: tela para o gestor da escola personalizar (chave `escola_pode_personalizar`); sem edição de escopo de rascunho existente (criar outro); navegador real.

## Fase 6, fatia 16
- Mutações mortas: confirmação de pendências, justificativa, autorização da turma, link só para gestão, trava do ano fechado. Pendente: telas de fechar/reabrir ano (com evadidos), recuperação e conselho; N+1 em `pendencias_do_periodo` por período (não medido); navegador real. A tela importa `_obter_turma` (privada) de `fechamento` para reutilizar a autorização.

## Fase 6, fatia 17
- Mutações mortas: evadidos ignorados, justificativa fixa, lista de canceladas, detecção do ano fechado. Não medido: consultas N+1 da lista de resultados; sem leitura auditada da lista de resultados (nomes aparecem na tela); matrícula continua ativa após fechar o ano (decisão aberta); navegador real. Pendente: recuperação e conselho nas telas.

## Fase 6, fatia 18
- Mutações mortas: autorização, tudo-ou-nada, filtro do conselho por gestão e por resultado. Mutante equivalente: `_inteiro` no id do conselho (o serviço já converte com segurança). Pendente: acesso do coordenador (chave da rede) às telas de notas/recuperação; N+1 de `calcular_resultado` por estudante; navegador real.

## Fase 6, fatia 19
- Mutações mortas: coordenador na lista de turmas, checagem do papel e da chave, troca da checagem na recuperação, boletim só para secretaria/professor, link de frequência. Pendente: coordenador sem leitura do boletim da turma (decisão: só lança); painel do coordenador ainda lista turmas pela mesma regra; navegador real.

## Fase 6, fatia 20
- Mutações mortas: escola vinda do formulário, autorização da tela, filtro de escola na publicação, regra de escopo nas telas individuais, link. Pendente: sem aviso sobre qual modelo prevalece (precedência disciplina > etapa > escola > rede) na tela; gestor só vê modelos de escola (não os da rede, para comparar); navegador real.

## Fase 6, fatia 21 (navegador)
- Verificado no Chromium: console/CSP, rótulos, overflow e alvos de toque nas 16 telas (só como administrador, dados de teste). NÃO verificado: leitor de tela real, navegação só por teclado, zoom 200%, Safari/Firefox, telas como professor/responsável/aluno, estados de erro, contraste medido em pixels (só pelos tokens), tabela de fechamento no celular ainda exige rolagem lateral na coluna Ação. A verificação foi feita com script descartável (não está no repositório).

## Fase 6, fatia 22 (teclado e zoom)
- Verificado no Chromium: ordem de Tab e contorno no painel/turma (professor) e painel (responsável), salto para o conteúdo, reflow a 200% em 320 px nesses dois. NÃO verificado: leitor de tela real (NVDA/VoiceOver/TalkBack), teclado em todas as telas e formulários, reflow nas demais telas com texto a 200%, Firefox/Safari, aluno (não existe tela). A verificação foi por script descartável.

## Fase 6, fatia 23
- Mutações mortas: separador do nome, ordem dia/mês, ação enviada ao serviço. Mutante equivalente: limite de linhas na tela (o serviço já limita a quantidade de períodos); serve só para não processar entradas enormes. Pendente: a suíte completa em PostgreSQL já passa de 2 minutos (rodar em segundo plano); navegador real não verificado para esta seção.

## Fase 6, fatia 24
- Mutações mortas: trava de notas, limite do critério, prazo/período fechado, retorno sem mudança, soma só das outras avaliações. Não coberto: corrida de duas edições simultâneas (a trava é `select_for_update` na disciplina, sem teste de concorrência); navegador real; troca de critério da avaliação (não permitida: excluir e recriar).

## Fase 7, passo 1 (infraestrutura da API)
- Mutações mortas: ver CHANGELOG. Mutante equivalente: checagem `is_active` na permissão (o backend de sessão já recusa usuário inativo); mantida como defesa para o token do passo 2, onde precisa de teste próprio.
- NÃO verificado: limite de requisições com vários processos (o cache padrão é por processo; em produção exige cache compartilhado — Fase 10); CSRF em escrita (ainda não há endpoint de escrita); fluxo OAuth/PKCE e sua integração com o MFA (passo 2); desempenho.

## Fase 7, passo 2 (OAuth)
- NÃO verificado: app móvel real; navegador do sistema no celular; relógio/expiração em produção; concorrência de refresh simultâneo (dois pedidos com o mesmo refresh: o segundo é tratado como reuso e derruba a cadeia — risco de deslogar o usuário em rede ruim; avaliar `REFRESH_TOKEN_GRACE_PERIOD_SECONDS` pequeno). Resolvido: limite no endpoint de token e API para revogar aplicativos (sem tela web ainda). Pendente: `cleartokens` agendado (Fase 10); `iss` depende do host correto atrás do proxy.

## Fase 7, passo 4 (integrações)
- NÃO verificado: qualquer API real do RH ou da Merenda (não existem); TLS real (testes usam laço local com HTTP explicitamente liberado); comportamento sob lentidão prolongada. Disjuntor testado com servidor local e relógio simulado. Pendente: cache com política de atualização, agendamento do envio, credenciais por rede, conferência de lotação pela gestão.
- Mutantes equivalentes: `time.sleep` de espera entre tentativas (tempo, não correção); no limite de tamanho a leitura já trunca em 1 MB+1 byte.

## Fase 7 passo 3d (API professor: avaliações por critério)
- Mutações mortas: sem notas nulas (apagar), status do DELETE, contagem de notas, filtro de período. Equivalente: checagem de acesso em `_grade_de_notas` no POST (o serviço repete a autorização). Não verificado: concorrência de duas edições (trava `select_for_update` do serviço, sem teste de concorrência), N+1 além da anotação `Count`, app móvel real. Pendente: recuperação, parecer/conceitos, planejamento, calendário.

## Fase 7 passo 3e (API professor: recuperação e conselho)
- Mutações mortas: conselho só para gestão, lote atômico, faltas pendentes de conselho, recuperação lida, só matrículas ativas. Não verificado: concorrência entre lançamento de recuperação e decisão de conselho (trava de turma do serviço, sem teste de concorrência), N+1 de `calcular_resultado` por estudante (uma consulta por linha; turmas grandes podem precisar de paginação ou cálculo em lote), app móvel real.

## Fase 7 passo 3f (API professor: parecer, desenvolvimento, conceitos)
- Mutações mortas: leitura restrita a administração/professor, lote atômico (parecer e conceitos), período do mesmo ano, texto estrito. Equivalente: recusa de descritor em modelo de conceito (o serviço repete). Não verificado: concorrência entre dois professores gravando o mesmo parecer, app móvel real, retenção/minimização de texto de parecer (LGPD) — decisão de política pendente.

## Fase 7 passo 3g (API professor: calendário e pendências)
- Mutações mortas: filtro de escola e de rede dos eventos, limite de 400 dias, período fechado, período futuro, só minhas disciplinas, só a disciplina da pendência. Não verificado: desempenho de `pendencias_do_periodo` para professor com muitas turmas (3 consultas por turma e período, sem paginação), pendência de frequência (não definida), parecer da Educação Infantil.

## Fase 7 passo 3h (API responsável: frequência e calendário)
- Mutações mortas: vínculo na frequência e no calendário, auditoria, filtros de data, ordem, filtro de escola e de rede, intervalo obrigatório e limite de dias. Não verificado: desempenho da lista de frequência em anos longos (paginada, índice só pela unicidade aula+matrícula), retenção dos registros `frequencia.consultada` (LGPD), app móvel real.

## Fase 7 passo 3i (limite do OAuth)
- Mutações mortas: limite exato, IP, cabeçalho X-Forwarded-For, contador por endpoint, Retry-After, ambos os endpoints, isenção de CSRF, no-store. Equivalente: janela no nome da chave (o TTL do cache expira o contador). Não verificado: comportamento com vários processos/cache compartilhado e atrás de proxy.

## Indicadores de gestão (Fase 8, passo 1)
- Confirmado (testado): valores com base conhecida, "sem dados", exclusão de transferidos, presença só até a data da consulta, escopo/papéis, auditoria só com ids, página sem nome de estudante, número de consultas limitado.
- NÃO verificado: desempenho com rede grande (milhares de registros de frequência por consulta; calculado na hora, sem cache); confronto dos números com o censo/INEP (as fórmulas são nossas e documentadas, não as oficiais); leitura da tabela por leitor de tela.
- Pendente: indicadores por etapa e da rede inteira; distorção idade-série; evolução de aprendizagem; pendências de lançamento como indicador; exportação.

## Aprendix IA (Fase 8, passo 2)
- Confirmado: ver `docs/SEGURANCA.md` (seção Aprendix IA). NÃO verificado: qualquer provedor real, prompt injection contra modelo real, custo, retenção, telas. Telas de pedido/revisão e de ligar/desligar testadas por cliente HTTP (escape, CSRF, papéis). NÃO verificado: navegador real, leitor de tela, celular.

## Desempenho (Fase 9, passo 1)
- Confirmado: contagem de consultas constante com mais estudantes/escolas/turmas em 18 telas/APIs/serviços (1 `xfail` conhecido). NÃO verificado: tempo real, carga simultânea, `EXPLAIN`, rede grande. Detalhes em `docs/DESEMPENHO.md`.

## Segurança em lote (Fase 9, passo 2)
- Confirmado: ver `docs/SEGURANCA.md` (IDOR/BOLA em lote). Pendente: XSS em todas as telas que exibem texto digitado, upload (ainda não há upload de arquivo), sessão (fixação, expiração), limite de tentativas no login, CSRF em todos os POST do portal, cabeçalhos de segurança em produção.

## Concorrência entre operações diferentes (Fase 9, passo 3)
- Confirmado (PostgreSQL): fechar × lançar, renovar token × renovar token, revogar × usar. NÃO verificado: carga com dezenas de usuários reais, deadlocks entre matrícula × transferência × fechamento do ano, concorrência de escritas pela API HTTP em lote. A renovação simultânea do mesmo token deixa uma única nova sessão (o cliente que perde precisa refazer o login); não há período de tolerância para reenvio.
