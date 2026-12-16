# Segurança

Prioridade máxima do projeto. Esta página separa o que **existe e foi verificado** do que **ainda não existe**.

## Implementado e verificado (Fase 3)

| Controle | Onde | Verificação |
|---|---|---|
| `SECRET_KEY` e `ALLOWED_HOSTS` obrigatórios em produção | `config/settings/prod.py` | Testes falham o start sem eles |
| Sem segredos no código | `tests/test_config_seguranca.py` | Teste de regressão procura chaves e `.pem` |
| `DEBUG=False` em produção | `prod.py` | Teste |
| Redirecionamento HTTPS, HSTS (1 ano), cookies `Secure` | `prod.py` | Teste e `check --deploy` |
| Cookies `HttpOnly`, `SameSite=Lax` | `base.py` | Leitura de configuração |
| `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy` | `base.py` | Leitura de configuração |
| Senha com no mínimo 12 caracteres | `base.py` | Leitura de configuração |
| Dependências auditadas (`pip-audit`) e segredos varridos (gitleaks) no CI | `.github/workflows/ci.yml` | Executado no PR #1, verde |
| Contêiner sem root | `Dockerfile` | **Não executado** |

## Implementado e verificado (Fase 4, primeira fatia)

| Controle | Onde | Verificação |
|---|---|---|
| Autorização por vínculo (papel, escopo, vigência); superusuário ativo é exceção auditada | `apps/instituicoes/policies.py` | 42 testes de isolamento e integridade (IDOR/BOLA, escalada, vínculo vencido/futuro/inativo, restrições de banco); teste de mutação manual |
| 404 uniforme fora do escopo (não revela existência) | `policies.obter_escola` | Teste compara corpo de "alheia" e "inexistente" |
| 403 para papel insuficiente; nada muda e nada é auditado | `services.renomear_escola` | Testes |
| CSRF exigido em alteração | Middleware Django | Teste com `enforce_csrf_checks` |
| Resposta JSON com `nosniff` (nome com HTML não vira página) | views | Teste |
| E-mail único sem diferenciar caixa (app e banco); senha com hash; sem senha padrão | `apps/identidade` | Testes |
| Restrições de integridade dos vínculos no banco | `Vinculo.Meta.constraints` | Testes contra PostgreSQL |
| Auditoria append-only (ORM + gatilho PostgreSQL), sanitização, IP só de `REMOTE_ADDR` | `apps/auditoria` | Testes; gatilho exige PostgreSQL |
| Alteração de escola com `select_for_update` e auditoria antes/depois | `services.renomear_escola` | Auditoria testada; **concorrência não testada** |

## Implementado e verificado (Fase 4, segunda fatia: login)

| Controle | Onde | Verificação |
|---|---|---|
| Limite de tentativas por e-mail e por IP, janela deslizante, igual para contas inexistentes | `apps/identidade/tentativas.py` | 20+ testes de abuso; mutação manual (5 sabotagens detectadas); navegador real |
| Bloqueado = 429 sem verificar a senha nem registrar nova tentativa | `EntrarView` | Testes e navegador |
| Mensagem de erro genérica (não distingue conta inexistente de senha errada) | template | Teste compara as páginas |
| Senha digitada nunca é gravada (auditoria nem tentativas) | `EntrarView` | Teste procura a senha nas tabelas |
| IP só de `REMOTE_ADDR` (`X-Forwarded-For` ignorado) | `tentativas.ip_da_requisicao` | Teste e mutação |
| Redirect pós-login só interno; logout só por POST; CSRF no login; sessão renovada ao entrar | Django `LoginView`/`LogoutView` | Testes |
| Entradas hostis (e-mail de 5000 caracteres, campos ausentes, SQL no e-mail) | form e `normalizar_email` | Testes |

## Acesso de superusuário (decisão de 23/11/2026)

| Controle | Onde | Verificação |
|---|---|---|
| Superusuário ativo acessa qualquer escola; `is_staff` sozinho não; inativo ou revogado perde o acesso | `apps/instituicoes/policies.py` | 17 testes; mutação manual (5 sabotagens detectadas) |
| Acesso que só existe por ser superusuário é auditado como privilegiado (consulta e alteração) | `views.detalhe`, `services.renomear_escola` | Testes |

**Risco residual:** conta de superusuário comprometida = acesso a tudo. Poucos superusuários e MFA (abaixo) são requisitos antes da produção; MFA agora existe.

## MFA (TOTP) — Fase 4, terceira fatia

| Controle | Onde | Verificação |
|---|---|---|
| MFA obrigatório para superusuário, `is_staff` e vínculo vigente ADMIN_REDE/GESTOR/SECRETARIA (professor: opcional) | `identidade/mfa.py`, regra registrada por `instituicoes` | Testes por perfil, incl. vínculo vencido |
| Falha fechada: sem sessão verificada, políticas negam tudo e a API responde 403 `mfa_necessario` | `policies._autenticado`, `views._json_login` | Testes de view e de política direta; mutação |
| Configuração com QR (SVG inline) e chave manual; códigos de recuperação (10) mostrados uma única vez | `views_mfa.ConfigurarView` | Testes |
| Quem já tem autenticador não cadastra outro sem verificar (senha roubada não basta) | `ConfigurarView._bloqueado` | Teste; mutação |
| Limite de tentativas e anti-replay do código (django-otp); código de recuperação de uso único | django-otp | Testes (5 falhas bloqueiam até o código certo; replay; reuso) |
| Admin do Django só abre com MFA verificado e usa o login único (sem formulário próprio) | `admin_site.AdminSiteMfa` | Testes; mutação |
| `next` só interno; páginas sem cache; CSRF; segredos e códigos fora da auditoria | `views_mfa` | Testes; mutação |
| Dispositivo de outro usuário na sessão não verifica | django-otp middleware | Teste |

**Reset de MFA:** `python manage.py resetar_mfa --email X --motivo "..."` (motivo ≥ 10 caracteres) remove os dispositivos, encerra as sessões do usuário e grava `mfa.resetado` na auditoria. Exige acesso ao servidor. Testado.

## Núcleo acadêmico — Fase 5, primeira fatia

| Controle | Onde | Verificação |
|---|---|---|
| Matricular/encerrar exige secretaria, gestor ou admin da rede na escola da turma; fora do escopo = 404; professor = 403 | `matriculas/services.py` | Testes; mutação (papel e escopo detectados) |
| Estudante visível só por escola de cadastro ou de matrícula; outra rede nunca | `estudantes/policies.py` | Testes; mutação |
| Uma matrícula ativa por estudante/ano e vagas respeitadas sob concorrência | `select_for_update` + constraint parcial | 3 testes com threads em PostgreSQL; mutação (lock e constraint detectados) |
| Estados incoerentes recusados no banco; PROTECT impede apagar estudante/turma com matrícula | constraints, `on_delete=PROTECT` | Testes |
| Auditoria de cadastro, matrícula e encerramento, sem nome do estudante; acesso privilegiado marcado | serviços | Testes |

| Frequência: professor só na disciplina atribuída (com vínculo vigente); outra escola = 404; tudo-ou-nada; matrículas da turma e vigentes; auditoria antes/depois por id | `frequencia/services.py` | 50 testes; 10 mutações detectadas |

| Atribuição de professor e criação de evento só por gestor/admin; professor exige vínculo vigente na escola | `estrutura_academica/services.py` | 18 testes; 11 mutações detectadas |

| Notas, recuperação e conselho: professor atribuído com vínculo vigente (ou administração) lança; só gestor/admin decide conselho; fora do escopo = 404; valor 0–10 validado no serviço e no banco; auditoria antes/depois por id | `avaliacao/services.py` | 94 testes; 15 de 18 mutações detectadas (2 equivalentes por defesa em profundidade no `save()`, 1 lock não provado) |

| Responsável: acesso só a estudantes com vínculo vigente e conta ativa; conta sem acesso a escolas; vincular exige secretaria ou acima; associar conta exige gestor/admin e conta sem perfil escolar | `responsaveis/` | 26 testes; 13 mutações detectadas (1 lacuna de teste achada e corrigida) |

**Limites dos responsáveis:** `policies.estudantes_do_responsavel` ainda não é usada por nenhum endpoint/tela (portal na Fase 6/7: toda consulta deverá passar por ela e ser auditada); não há convite/ativação de conta pelo próprio responsável nem verificação de identidade do responsável (a associação é manual); sem MFA obrigatório para responsável; um mesmo responsável é criado por vínculo (sem reaproveitar cadastro entre irmãos, pendente); sem guarda/restrição judicial (impedir acesso de um responsável).

**Limites da avaliação:** o `select_for_update` ao lançar nota não é provado por teste (a unicidade e a transação mantêm a consistência); não há fechamento de período (nota pode ser alterada a qualquer momento, sempre auditada: definir prazo e papel para correção tardia); resultado final do ano não é persistido; sem pesos/composição da nota do período; sem endpoint/tela.

**Limites da frequência:** o `select_for_update` por registro não é provado pelos testes (removê-lo não quebra nenhum teste; a consistência hoje vem da restrição única e da transação); não há prazo para corrigir frequência passada (a correção é auditada, mas deveria exigir justificativa ou papel superior após N dias, regra de negócio a definir com a rede); a atribuição de professor à grade ainda não tem serviço próprio (só pelo banco/testes), e sem calendário letivo (feriados, recessos) lança-se em qualquer data do ano letivo; sem endpoint/tela.

**Limites:** a checagem "estudante já tem matrícula ativa" no serviço é redundante com a restrição do banco (mutante equivalente: o resultado é o mesmo, só muda a mensagem de erro); a regra "mesma rede" fica no `save()` (bulk_create contorna); serviços ainda sem endpoints HTTP/API (Fases 6–7); sem leitura de estudante auditada (consulta de dados de menores deveria ser auditada quando houver telas); transferência entre escolas ainda não modelada.

## Content Security Policy

`default-src 'none'`; script/estilo/imagem(+data:)/fonte/conexão só de `'self'`; `frame-ancestors 'none'`; `form-action 'self'`; `base-uri`/`object-src` nenhum. Middleware nativo do Django 6.1. Testes verificam o cabeçalho (incl. na API JSON) e que as páginas de MFA não têm script ou estilo inline. **Não verificado:** páginas do admin do Django e o QR (SVG inline, sem estilo inline) em navegador real; se o admin quebrar por CSP, tratar com política própria só para ele, sem afrouxar o resto.

**Limites conhecidos (não verificados / pendentes):** nunca testado com aplicativo autenticador real nem em navegador; reset de MFA só por comando no servidor (sem tela); códigos de recuperação guardados em texto no banco (padrão do django-otp); sem opção de gerar novos códigos nem de listar/remover dispositivos; TOTP é phishable (WebAuthn seria superior; avaliar depois); sessão verificada dura como a sessão (1 h).

## Decisões que dependem do domínio

`SECURE_HSTS_INCLUDE_SUBDOMAINS` (variável `SECURE_HSTS_INCLUDE_SUBDOMAINS`, padrão `false`) e preload ficam desligados até o domínio de implantação ser definido. Os avisos `security.W005` e `security.W021` do `check --deploy` estão silenciados de propósito por esse motivo. Ligar HSTS em subdomínios sem certeza pode tirar do ar outros serviços do mesmo domínio.

## Ainda não existe (planejado, Fase 4 em diante)

- Recuperação segura de senha por e-mail (restante da Fase 4; depende de decisão sobre o provedor de e-mail) e fluxo de reset de MFA.
- Configuração de proxy confiável: sem ela, o limite por IP é inseguro em produção (ver STATUS_GERAL).
- Papel de banco sem UPDATE/DELETE na auditoria e invariantes entre tabelas no banco (Fase 10 / próxima fatia).
- Limite de requisições nos endpoints.
- Política de upload de arquivos.
- Proteção de dados conforme a LGPD (retenção, exportação, anonimização).
- Backup com restauração comprovada.

## Regras

- Nunca versionar segredos, `.env`, chaves `.pem` ou dados reais. O `.gitignore` bloqueia os padrões comuns; o CI varre o repositório.
- Se um segredo for versionado por engano, tratá-lo como comprometido e rotacioná-lo: apagar o arquivo não basta.
- Nenhum dado real de alunos em testes, fixtures ou demonstrações.

## Períodos e coordenador (etapa A)
- Configuração de períodos: autorização por objeto (404 fora da rede, 403 sem papel), auditoria com antes/depois, acesso de superusuário marcado como privilegiado. Confirmado por testes.
- Coordenador: confirmado por teste que não lança nota, recuperação, conselho, frequência, matrícula nem vínculo de responsável.

## Modelos e chaves de avaliação (etapa B)
- Confirmado por testes: configuração e escalas só do administrador da rede; modelo de escola só do gestor da escola quando a rede permite; fora do escopo = 404; superusuário auditado como privilegiado; entradas numéricas rejeitam NaN, Infinity, booleanos, negativos e mais de duas casas.
- Não verificado: carga e concorrência de publicação.

## Lançamento por critério (etapa C)
- Mesma autorização do lançamento de nota (professor atribuído, administração da escola, coordenador só com a chave); fora do escopo = 404; superusuário auditado como privilegiado. Entradas numéricas rejeitam NaN, Infinity, booleanos, negativos, excesso e mais de duas casas. Auditoria sem nomes de alunos.

## Regras de resultado (etapa D)
- Definir regra segue a autorização do modelo (admin da rede; gestor da escola só com a chave). Regra publicada é imutável em save/delete (não por gatilho no banco). Fórmulas enumeradas e validadas; entradas numéricas rejeitam NaN, booleanos e fora de faixa; constraints no banco para faixas e valores conhecidos.

## Fechamento e resultado final (etapa E)
- Fechar e reabrir período/ano: só gestor da escola ou administrador da rede (403 para os demais, 404 fora do escopo); superusuário auditado como privilegiado. Reabertura exige justificativa e fica na auditoria com o resultado anterior por id (sem nomes). Resultado final é imutável no modelo (save recusa alteração) e por constraint de valores.

## Parecer, desenvolvimento e conceitos (etapa F)
- Dados pedagógicos de crianças: o texto do parecer e do desenvolvimento nunca vai para a auditoria (só tamanhos, ids e sigla do conceito). Leitura por `registros_da_matricula` segue o escopo (404 fora dele). Quem registra: professor da turma, secretaria/gestão/administração, coordenador só com a chave da rede; superusuário auditado como privilegiado.
- Texto validado no backend (tipo, NFC, sem caracteres de controle, limites); nível de conceito deve pertencer à escala do modelo aplicável.

## Boletim e relatório (etapa G)
- Só leitura, sem auditoria de leitura (pendente, junto das telas). Equipe: administração da escola ou professor da turma (404 para os demais). Responsável: só filho com vínculo vigente e conta ativa; parecer geral só com a chave da rede ligada e período fechado. Relatório: só gestão/administração (403 papel insuficiente, 404 fora do escopo).

## Telas do portal (Fase 6, fatia 1)
- Telas só com GET, login e MFA obrigatórios (redirecionam), fora do escopo 404. Textos de parecer saem escapados pelo template (testado com HTML). Sem JavaScript e sem estilo inline (CSP intacta). Leitura de boletim ainda sem auditoria de leitura.

## API v1 e OAuth (Fase 7, passos 1–2)
- Confirmado em teste: sem login 401; MFA pendente 403 `mfa_pendente`; erros sem detalhe interno; `no-store`; limite por IP não burlável por `X-Forwarded-For` (`NUM_PROXIES=0`); esquema OpenAPI só para autenticados.
- OAuth: cliente público + PKCE S256 obrigatório, código de uso único (60 s), `redirect_uri` exato, refresh com rotação e revogação da cadeia no reuso, tokens só como hash, nenhuma emissão sem MFA verificado, `resetar_mfa` revoga tokens. Escopo do token restringe, nunca amplia; autorização continua pelos vínculos.
- Corrigido (Fase 11, confirmado por teste): refresh token revogado entre a validação e a gravação (outra renovação, detecção de reuso ou revogação do aplicativo) ainda emitia sessão nova. Agora é relido sob trava na transação da gravação; `tests/test_api_oauth_reuso.py`.
- Risco aberto (Confirmado): refresh simultâneo legítimo é lido como reuso e derruba a cadeia (o app precisa renovar um de cada vez).
- Riscos abertos (Provável): endpoint de token com limite por IP (30/min) mas cache por processo; limitador da API é por processo (cache local) até a Fase 10; sem teste com app real.

## Aprendix IA (Fase 8, passo 2)
- **Confirmado (testado):** desligada por padrão (chave global `IA_HABILITADA` + chave por rede, só o administrador da rede liga);  papéis (professor/coordenação/gestão; resumo de indicadores só gestão/coordenação; secretaria nunca); escola fora do escopo é 404; pedido com CPF, e-mail, telefone, número de 8+ dígitos ou nome de estudante da rede é recusado antes de qualquer chamada; instrução fixa separada do conteúdo (marcadores do usuário removidos); resposta é sempre rascunho `pendente`, revisado só pelo autor, uma vez; nada escolar é alterado; pedido não é guardado nem auditado (só hash e tamanho); limite diário por usuário com trava (teste com 5 fios em PostgreSQL); falha do provedor não vaza detalhe.
- **Verificado só à mão (sem teste automático):** em produção `IA_HABILITADA=true` com o provedor simulado impede a inicialização (`ImproperlyConfigured`).
- **Não verificado / limites:** nenhum provedor real existe (só o simulado) — contrato, base legal, local de processamento e eventual contrato de operador (LGPD) dependem de decisão do usuário; a detecção de dado pessoal é heurística (não pega apelido, nome só de responsável/professor, dado em imagem); prompt injection foi testada só quanto à estrutura enviada, não contra um modelo real; custo por rede não é medido (só contagem por usuário/dia); retenção do texto gerado indefinida.

## Verificação de IDOR/BOLA em lote (Fase 9, passo 2)
- **Confirmado (testado):** `tests/test_seguranca_rotas.py` enumera as rotas do portal e da API v1 e **falha se surgir rota nova sem classificação**. Para as 32 rotas com objeto (escola, rede, turma, disciplina, matrícula, avaliação, ano, modelo, aplicativo), quatro tipos de intruso (gestor de outra rede, gestor de outra escola, sem vínculo e professor não atribuído) recebem só 403/404/405 em todos os métodos (GET/POST no portal; GET/POST/PUT/PATCH/DELETE na API, com token do escopo certo para o escopo não mascarar a falha). Sem login: 302 para `/entrar/` ou 401/403. Controle positivo: o dono não recebe 403/404 (prova que o id usado é válido).
- **Achado corrigido:** `PATCH /professor/avaliacoes/<id>/` e `PUT /professor/avaliacoes/<id>/notas/` validavam o corpo antes de autorizar (um intruso recebia 400, não 404). Não revelava a existência do objeto, mas quebrava o padrão "autorizar primeiro"; agora autorizam antes.
- **Não verificado / limites:** só rotas com `pk` de objeto; os intrusos são os da massa de teste (não há teste com coordenador/secretaria de outra escola em cada rota); corpos reais válidos de escrita não são enviados (só `{}`), então a camada de escrita depois da autorização tem seus próprios testes por funcionalidade; XSS, upload e fixação de sessão não estão neste teste.

## Verificação web em lote (CSRF, XSS, CSP, sessão)
Confirmado por `tests/test_seguranca_web.py` (executado, 127 casos). Não verificado: XSS em navegador real (só inspeção do HTML), CSP em navegadores, troca de senha encerrando outras sessões (não há troca de senha pela interface ainda), cabeçalhos atrás do proxy real (Fase 10).



## Contas de aluno (Fase 11)
- Dados de menores: a conta só enxerga a própria matrícula (404 para qualquer outra); sem pareceres; sem listas de colegas; sem exportação.
- Escopo OAuth `aluno` separado do `responsavel` e do `perfil`; token de um escopo não abre o outro (testado).
- Associação de conta só por gestor/admin, auditada (ids). Um perfil por conta.
- Ativação: link de uso único, 72 h, entregue em mãos (sem e-mail). O link é segredo: quem o tem define a senha. Não vai para auditoria nem para logs de query (está no caminho; o log de acesso não registra caminho completo — **não verificado** no proxy real).
- **Pendente**: envio por e-mail (sem provedor), recuperação de senha autoatendida (hoje a gestão gera novo link), histórico de aprendizagem.

## Comunicados (Fase 11, etapa 4a)
- Autorização no serviço, por escola/turma/papel; destinatário só enxerga o que recebe (matrícula ativa); IDs de outra escola/rede dão 404.
- Versões imutáveis (save/delete bloqueados) = histórico confiável; confirmação de leitura única por conta (constraint) e idempotente.
- Corpo em texto simples, escapado na tela; auditoria sem o conteúdo. Pendente: API v1 para apps, notificações push/e-mail (sem provedor), anexos (não suportados de propósito).

## Planejamento pedagógico (Fase 11, etapa 4b)
- Autoria exclusiva do professor titular; gestão lê, não assina. Rascunho privado ao autor (404 para os demais, sem revelar existência). Versões imutáveis (save/delete bloqueados) formam o histórico; texto simples escapado; auditoria sem conteúdo.
- Pendente: API v1 para apps; definir se alunos/responsáveis verão planos publicados (hoje não).
