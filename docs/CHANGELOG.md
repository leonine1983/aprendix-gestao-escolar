# Changelog

## Segurança — corrida na renovação do token OAuth
- **Corrigido:** um refresh token revogado enquanto a renovação estava em andamento ainda gerava tokens novos. Efeitos reproduzidos: duas sessões a partir de um token, cadeia revogada por reuso que "ressuscitava" e **aplicativo revogado pelo usuário que continuava com acesso**. `Validador` agora relê o token sob trava ao gravar e recusa (`400 invalid_grant`, revogando a cadeia).
- Revogar aplicativo faz uma segunda passagem, para não continuar listando o app por um token órfão criado durante a revogação.
- Testes: `tests/test_api_oauth_reuso.py` (4) e um novo em `test_concorrencia_integridade.py`; 4 mutações mortas; o teste antes instável passou 60 de 60 vezes.

## Fase 11 — design system v1, login e painel por perfil
- `aprendix.css` adota a identidade "caderno digital" da página inicial (tokens `--margem`, `--pauta`, `--titulo` serifada; foco âmbar; claro/escuro). Componentes novos: `.saudacao`, `.perfil-selo`, `.grupo`, `.estado-vazio`; cartões com margem vermelha; entrada de página só sem `prefers-reduced-motion` (inclui `@view-transition`, progressivo).
- Painel (`portal/painel.html`): saudação, selos dos acessos (Equipe da escola, Gestão, Administração da rede, Estudante, Responsável, Plataforma) e seções agrupadas por perfil. Nenhuma regra de acesso mudou: mesmos dados de contexto e mesmos links (indicadores e IA continuam seções próprias).
- Login e telas de identidade (`entrar.css`, usado também por MFA e ativação): mesmos tokens do portal, cartão centralizado, marca que leva à página inicial.
- Testes: `tests/test_identidade_visual.py` (tokens iguais aos do portal, contraste AA nos dois temas, movimento reduzido, sem estilo/script inline); `test_portal_contraste.py` cobre também foco e margem; `test_portal.py` cobre os selos. Verificado por captura de tela (login e painel, desktop e celular, claro e escuro). Leitor de tela real: não verificado.

## Fase 11 — página inicial pública
- `/` (`portal:inicio`): página pública estática (sem JS, sem fonte/recurso externo, CSP intacta) com o conceito de caderno digital e um diário de classe de exemplo (nomes fictícios). Quem já entrou é redirecionado ao painel. Copy só afirma o que existe hoje (sem selos, depoimentos ou números). Claro/escuro, responsiva, animação única desligada com `prefers-reduced-motion`.
- Testes: `tests/test_inicio.py` (23: conteúdo, sem script/estilo inline, cabeçalhos, só GET, redirect, contraste AA nos dois temas, movimento reduzido). Verificado por captura de tela em desktop, celular e tema escuro (sem rolagem horizontal). Acessibilidade com leitor de tela real: não verificada.

## Fase 11 — API v1 de comunicados e planejamento
- Aluno: `GET /api/v1/aluno/comunicados/`, `POST /api/v1/aluno/comunicados/<id>/leitura/` (204, idempotente). Responsável: equivalentes em `/api/v1/responsavel/comunicados/`. Estado por conta: nova/atualizada/lida; só matrículas ativas; quem não recebe vê lista vazia e 404 ao confirmar.
- Professor: `GET|POST /api/v1/professor/disciplinas/<id>/planos/`, `GET|PUT /api/v1/professor/planos/<id>/`, `POST /api/v1/professor/planos/<id>/publicar/`. Autoriza (404/403) ANTES de validar o corpo (`exigir_titular`/`exigir_autor`).
- OpenAPI regenerado; testes `tests/test_api_comunicacao.py` (15), rotas no IDOR/CSRF em lote; 8 mutações mortas. Suíte PG: 2030 passed, 4 skipped.

## Fase 11 — planejamento pedagógico (etapa 4b)
- App `planejamento` (migration `0001`): `PlanoDeAula` (disciplina da turma, data dentro do ano letivo, tema, objetivos, atividades, rascunho/publicado) e `PlanoVersao` (imutável; cada edição real cria versão).
- Escreve (criar/editar/publicar) só o professor atribuído à disciplina, e só o autor enquanto ainda for o titular. Rascunho: só o autor vê. Publicado: autor, coordenador, gestor e administrador da escola; secretaria, outros professores, alunos e responsáveis não veem (404). Outra escola/rede: 404; MFA pendente: 403.
- Telas: `/disciplinas/<id>/planos/`, `/planos/<id>/`, `/escolas/<id>/planejamento/` (publicados, filtro de datas, 200 linhas); link "Planos de aula" na turma e atalho no painel.
- Auditoria só com ids/estado/versão. Testes: `tests/test_planejamento.py` (33) + rotas no IDOR/CSRF/XSS em lote; 11 mutações mortas. Pendente: API v1, vínculo com calendário/avaliações, compartilhamento com aluno.

## Fase 11 — comunicados (etapa 4a)
- App `comunicados`: `Comunicado` (escola toda ou uma turma), versões imutáveis (`ComunicadoVersao`), confirmação de leitura por conta (`LeituraComunicado`, vale pela versão lida: edição volta a "atualizada"). Migration `comunicados.0001`.
- Quem publica: gestão/secretaria/coordenação (escola ou turma); professor só para turmas em que leciona. Editar/arquivar/acompanhar: autor (enquanto ainda puder publicar) ou equipe gestora da escola. Fora do escopo: 404; papel insuficiente: 403; MFA pendente barra a equipe.
- Quem recebe: alunos e responsáveis com matrícula ATIVA (escola ou turma); arquivado some. Texto é sempre simples e escapado; auditoria só com ids e tamanhos.
- Telas: `/escolas/<id>/comunicados/`, `/comunicados/<id>/` (editar, arquivar, histórico, quem confirmou — até 500 linhas), `/caixa/comunicados/` e confirmação POST; atalhos no painel.
- Testes: `tests/test_comunicados.py` (40), rotas no IDOR/CSRF em lote; 10 mutações mortas. API v1 de comunicados: pendente.


## Fase 11 — painel da plataforma para a IA
- Tela `/plataforma/ia/` (só superusuário com MFA; os demais veem 404): ligar/desligar a IA na plataforma, provedor, modelo, plano, aceite dos riscos do plano gratuito, chave da API **somente de escrita** e botão "testar conexão" (texto fixo, sem dados de ninguém, intervalo mínimo de 10 s).
- `ConfiguracaoPlataformaIA` (linha única; migration `ia.0002`): se existir, vale sobre as variáveis de ambiente. Chave cifrada com Fernet usando `SEGREDOS_CHAVES` (várias = rotação); nunca volta para a tela, nem para a auditoria (só "segredo_alterado"); sem `SEGREDOS_CHAVES` a chave não é gravada.
- Validações no salvamento: Gemini exige modelo e plano; plano gratuito ligado exige aceite; provedor simulado só ligado em desenvolvimento; ligar sem chave é recusado.
- Testes: `tests/test_painel_ia.py` (33), 12 mutações mortas.

## Fase 11 — IA com Gemini (etapa 3)
- `ProvedorGemini` (REST, chave só em `GEMINI_API_KEY`, modelo em `GEMINI_MODELO`, timeouts, teto de saída e de resposta, sem retry, erros genéricos sem chave/corpo).
- Produção recusa Gemini sem chave/modelo/plano declarado e **recusa plano gratuito sem aceite explícito** (`GEMINI_ACEITA_GRATUITO_EM_PRODUCAO`).
- `docs/IA.md`: dados enviados, termos do plano gratuito (menores, uso de dados), riscos abertos.
- Testes: `tests/test_gemini.py` (23), 10 mutações mortas. Nenhuma chamada real feita.

## Fase 11 — contas de aluno (2ª fatia: ativação e tela web)
- Ativação de conta por link de uso único (`/conta/ativar/<uid>/<token>/`): token do Django com sal próprio, validade 72 h (`PASSWORD_RESET_TIMEOUT`), invalida ao definir a senha/entrar; validadores de senha; resposta única para link inválido/vencido/usado; CSRF; auditoria `conta.senha_definida` (sem token).
- `gerar_ativacao_aluno` (só gestão) e comando `gerar_ativacao_aluno --estudante --gestor` (registra `via: comando`). Não há envio de e-mail (nenhum provedor configurado): o link é entregue em mãos pela escola.
- Portal do aluno: seção "Meu boletim" no painel e `/aluno/boletim/<pk>/` (404 fora da própria matrícula; sem pareceres).
- Restaurado `.env.example` (apagado por commit direto na `main`, o que quebrava `tests/test_dotenv.py`).
- Testes: `tests/test_ativacao.py` (13), rotas do aluno no IDOR; 9 mutações mortas.

## Fase 11 — contas de aluno (1ª fatia: backend e API)
- `Estudante.conta` (OneToOne, migration `estudantes.0002_estudante_conta`): login individual do estudante; um perfil por conta (não pode ter vínculo escolar, ser responsável, staff ou superusuária) e vice-versa.
- Serviços `associar_conta_aluno` / `desassociar_conta_aluno` (só gestor da escola de cadastro ou admin da rede; auditados só com ids).
- Política `estudantes_do_aluno`: o aluno só enxerga a si mesmo; conta inativa não enxerga nada.
- API `/api/v1/aluno/` (escopo OAuth `aluno`): matrículas, boletim, frequência, calendário; somente leitura; sem pareceres (decisão conservadora, mesmo se a rede liberar ao responsável); leituras auditadas com perfil `aluno`.
- Testes: `tests/test_aluno.py` (20) com 12 mutações mortas.

## Fase 11 — `.env` em desenvolvimento
- `config.env.carregar_dotenv`: `config.settings.dev` lê o `.env` da raiz (sem sobrescrever o ambiente real; produção e testes nunca leem). `.env.example` ajustado para uso local (`DB_HOST=127.0.0.1`, variáveis de produção comentadas); `docker-compose.yml` define `DB_HOST=db`; README com passo a passo para Windows.

## Fase 11 — governança
- **Segurança**: Django 6.1.3 → 6.1.4 (pip-audit do CI acusou 7 CVEs corrigidas na 6.1.4; CVE-2026-132092, -132809, -115868, -127929, -124827, -119642, -125673).
- ADR 011 (diretriz executiva aprovada), CODEOWNERS, modelo de PR, Dependabot, SECURITY.md.

## [Não lançado]

### Produção (Fase 10, passo 7: backup cifrado, retenção, agendamento, ADMIN_URL)
- Decisões por delegação do dono (10/12): cifragem `age` obrigatória (dump nunca em claro), retenção 30 diários + 12 semanais, RPO 24 h, RTO alvo 4 h (não medido), agendamento systemd (`deploy/agendamento/`), `ADMIN_URL` padrão recusado em produção.
- `scripts/backup_pg.py`: `fazer --cifrar-para`, `verificar --identidade` (sem chave: "INCOMPLETO"), `limpar` (simulação por padrão); `scripts/rotina_backup.sh`. 15 testes novos (24 no arquivo) e 12 mutações mortas; rotina executada localmente de ponta a ponta.

### Produção (Fase 10, passo 6: cache compartilhado Redis)
- `REDIS_URL` (obrigatória em produção), `CACHES` com `RedisCache` e timeouts; `apps/api/contador.py` (contador atômico, falha aberta com erro no log); limite do OAuth e throttles da API usam o contador. Testes contra Redis real (atomicidade sob 40 threads, expiração, dois clientes) e de falha (cache quebrado, porta fechada); 9 mutações mortas. CI ganha serviço Redis. Suíte de testes força cache em memória. Dependência nova: `redis==8.2.0`.

### Produção (Fase 10, passo 5: análise estática)
- `bandit -ll` no CI (além das regras `S` do ruff). Único achado médio (`mark_safe` do QR de MFA) revisado e coberto por teste novo com mutação morta. Detalhes em `docs/PRODUCAO.md`.

### Produção (Fase 10, passo 4: implantação e imagem no CI)
- `docs/IMPLANTACAO.md`: pré-requisitos, passos, rollback, tarefas agendadas (`cleartokens`, `limpar_tentativas_login`, backup; comandos executados localmente). Simulação local de produção com gunicorn e PostgreSQL: saúde, 301/200 por `X-Forwarded-Proto`, host inválido 400, estáticos, cabeçalhos de segurança, 404 sem detalhes, logs JSON.
- Novo job `imagem` no CI: `docker build`, usuário sem root, `check --deploy` dentro da imagem, `migrate` e servidor real com testes de HTTP (primeira execução do `Dockerfile`).

### Produção (Fase 10, passo 3: logs estruturados e saúde)
- `config/logs.py`: formatador JSON, `RequestIdMiddleware` (primeiro da cadeia; `X-Request-ID` validado e devolvido), log de acesso sem query string/corpo/dados pessoais; JSON padrão em produção. `/saude/*` isentas do redirecionamento HTTPS. 19 testes novos e 12 mutações mortas.
- `docs/PROTECAO_MAIN.md`: proteção da `main` autorizada pelo dono, mas NÃO aplicada (a sessão não tem permissão de escrita nesse endpoint); passos prontos para quem for administrador.

### Produção (Fase 10, passo 2: IP do cliente atrás de proxy confiável)
- `apps/auditoria/ip.py::ip_do_cliente` + `PROXIES_CONFIAVEIS`: login, OAuth, limite da API (novos `apps/api/throttles.py`) e auditoria passam a usar o mesmo IP validado; padrão continua `REMOTE_ADDR`. 21 testes (regra, IPv6, cadeia forjada/malformada/gigante, e os quatro usos) e 12 mutações (2 equivalentes). `API_NUM_PROXIES` removida (DRF não é mais responsável pelo IP).

### Produção (Fase 10, passo 1: backup com restauração verificada)
- `scripts/backup_pg.py` (`fazer` / `verificar`): dump consistente por snapshot, manifesto por tabela (linhas + hash), restauração em banco temporário e comparação; arquivos 600. Provado localmente com o esquema real (55 tabelas, 15.178 linhas) e 9 testes + 7 mutações. Novo `docs/PRODUCAO.md` com o que ainda NÃO está resolvido (cifragem, agendamento/retenção, RPO/RTO, restauração em ambiente real).

### Medido (Fase 9, passo 6: tempo real e EXPLAIN)
- Novos `scripts/semear_perf.py` e `scripts/medir_desempenho.py`. Com 2.400 matrículas e 478 mil frequências: telas e APIs de 13 a 86 ms (mediana, 1 requisição por vez); `EXPLAIN` das consultas mais lentas sem varredura sequencial em tabela grande; nenhum índice criado (sem prova de ganho). Detalhes e limites em `docs/DESEMPENHO.md`. Carga/concorrência de servidor real continua NÃO verificada.

### Desempenho (Fase 9, passo 5: pendências do professor em lote)
- `GET /api/v1/professor/pendencias/` fazia uma rodada de consultas por turma × período. Novo `avaliacao.fechamento.pendencias_em_lote(pares)` (mesma regra e mesma ordem de `pendencias_do_periodo`, escolha do modelo de parecer em memória); o `xfail` estrito de `test_desempenho` virou teste passando: o número de consultas não cresce mais com turmas.
- Equivalência lote × individual em turma de notas (com buracos e matrícula transferida), turma de parecer e escolha do modelo por escola, etapa e especificidade. 7 mutações mortas (2 sobreviveram até existirem os testes de escolha de modelo).

### Testado (Fase 9, passo 4: segurança web em lote)
- `tests/test_seguranca_web.py` (127 casos, sobre as rotas classificadas em `test_seguranca_rotas`): POST no portal sem token CSRF ou com token errado → 403 e nada gravado; escrita na API por sessão sem CSRF → 403/405; API sem credencial → 401; nomes de rede/escola/turma/disciplina/estudante com `<script>` saem escapados em todas as páginas do portal; nenhuma página tem script inline, manipulador `on*=` ou link `javascript:` e todas têm CSP sem `unsafe-inline`; páginas autenticadas sem `Cache-Control: public`; sessão antiga não vale após logout; sessão expirada pede novo login; sem segundo fator não entra; flags dos cookies.
- Mutações pegas: `|safe` nos templates, CSRF removido do middleware, script e manipulador inline no `base.html`, CSP com `unsafe-inline`. Nenhum bug novo achado. Limite de tentativas de login já tinha 17 testes (`tests/test_login.py`).
- Observação de desenho: a API aceita sessão do navegador além do token (`SessaoApi`), por isso a escrita por sessão exige CSRF.

### Corrigido e testado (Fase 9, passo 3: concorrência entre operações diferentes)
- **Bug real achado pelo teste:** duas renovações simultâneas do MESMO refresh token geravam erro 500 no `/api/oauth/token/` (o django-oauth-toolkit tropeçava no token de acesso apagado pela renovação vencedora). A cadeia já saía íntegra (no máximo uma sessão nova), mas o cliente recebia 500. Agora o endpoint responde `400 invalid_grant` (RFC 6749, `no-store`) para "registro sumiu/duplicado"; outros erros continuam sendo erro (`sem_erro_de_corrida` em `apps/api/oauth_urls.py`).
- `tests/test_concorrencia_integridade.py` (PostgreSQL, fios com barreira): fechar período × lançar a última nota (o período só fecha sem pendência se a nota existe; nunca nota recusada sem período fechado); fechar com pendências confirmadas × lançar (nota nunca gravada depois do fechamento, com a janela alargada de propósito para a corrida acontecer); renovação simultânea do mesmo token; revogar aplicativo × usar o token.
- Mutações: remover o tratamento da corrida e remover a trava da turma em `prazos.travar_turma` são pegas (a segunda só depois de alargar a janela; antes sobrevivia porque a corrida real quase nunca acontecia).

### Segurança (Fase 9, passo 2: IDOR/BOLA em lote)
- `tests/test_seguranca_rotas.py`: 112 verificações sobre todas as rotas com objeto do portal e da API (4 intrusos × todos os métodos, sem login, controle positivo) + teste que falha se uma rota nova não for classificada.
- Corrigido: `PATCH /professor/avaliacoes/<id>/` e `PUT .../notas/` validavam o corpo antes de autorizar; agora autorizam primeiro.
- Mutações: 5 testadas, todas mortas (uma equivalente por defesa em camadas: filtro de escola e de equipe na página da turma; o teste do professor não atribuído passou a cobrir a turma).

### Adicionado e corrigido (Fase 9, passo 1: desempenho)
- `python manage.py semear_demo` (`apps/estrutura_academica/demo.py`): rede fictícia reproduzível (escolas, turmas, estudantes, responsáveis, grade, frequência, notas; cenários de transferido, professor em duas escolas e turma sem notas). Só com `DEBUG`; recusa rede existente; senha só se pedida e nunca impressa; sem auditoria (grava em lote).
- `tests/test_desempenho.py`: 19 cenários × 2 testes exigem número de consultas constante com mais estudantes e com mais escolas/turmas. Achou e corrigiu: N+1 por estudante na recuperação (41 → 161 consultas; agora constante), por turma no painel e na página da turma, e por estudante no relatório da turma.
- Novos: `calcular_resultados_da_grade` (lote, igual ao individual), `policies.papeis_por_escola`, `acesso.turma_da_equipe`.
- Pendente e marcado `xfail(strict)`: `professor/pendencias/` cresce com turmas × períodos. Ver `docs/DESEMPENHO.md`.
- 5 testes de equivalência lote × individual; mutações: 7 testadas, todas mortas; 2 só depois de controlar as notas do teste (sobreviveram na primeira rodada).

### Adicionado (Fase 8, passo 3: telas do Aprendix IA)
- `/painel/escolas/<id>/ia/`: pedir um rascunho (tipos conforme o papel), revisar (aceitar, aceitar com edição, rejeitar) e ver os próprios rascunhos; `/painel/redes/<id>/ia/`: o administrador da rede liga/desliga a IA e define o limite diário. Atalhos no painel (só com a IA ligada na rede). Texto gerado sempre escapado; aviso fixo de que nada é aplicado sozinho e de que não se envia dado pessoal.
- Corrigido (achado pelos testes das telas): o serviço usava `type(usuario).objects`, que falha com o `request.user` (SimpleLazyObject); agora usa `get_user_model()`. Teste de regressão incluído.
- 15 testes de tela + 1 de regressão; 7 mutações mortas. Sem teste com leitor de tela real.

### Adicionado (Fase 8, passo 2: Aprendix IA — base)
- Novo app `apps/ia`: `ConfiguracaoIA` (por rede, desligada por padrão, limite diário por usuário) e `Sugestao` (rascunho gerado; guarda só hash e tamanho do pedido). Serviços `solicitar`, `revisar`, `configurar_ia`, `minhas_sugestoes`. Tipos: planejamento, atividade, avaliação e resumo dos indicadores (só números agregados).
- Regras: chave global `IA_HABILITADA` (padrão falso) + chave da rede; recusa pedido com dado pessoal; instrução do sistema fixa e conteúdo isolado por marcadores; resposta nunca aplicada automaticamente (revisão humana: aceitar, editar ou rejeitar, só o autor, uma vez); limite diário com trava; auditoria `ia.solicitada`/`ia.revisada`/`ia.falhou`/`ia.configurada` só com ids, tipo, tamanho. Em produção, `IA_HABILITADA` com o provedor simulado impede a inicialização.
- Só existe o provedor **simulado** (nenhum modelo real consultado). 31 testes; mutações: 13 testadas, 11 mortas de primeira; 2 sobreviventes tratados (verificação de número longo era redundante com a de telefone e foi removida; `from None` virou asserção).
- Falta: telas do portal (pedir, revisar, ligar/desligar), API, provedor real (decisão sobre contrato/base legal/local), custo e retenção.

### Adicionado (Fase 8, passo 1: indicadores de gestão)
- Novo app `apps/indicadores` (sem modelos): `catalogo.py` define cada indicador com nome, definição, fórmula, origem dos dados e período; `services.indicadores_da_escola` calcula por escola e por turma com consultas agregadas (sem carregar estudantes; nenhum dado pessoal no resultado). Indicadores: matrículas ativas, ocupação das vagas, presença nas aulas (falta justificada não conta como presença), aprovação, reprovação e abandono (resultado final do fechamento; transferidos fora da base).
- Sem base de cálculo o valor é "sem dados" (`valor: None`, `base: 0`), nunca zero nem estimativa. Arredondamento a 1 casa, meio para cima.
- Só gestão (admin da rede, gestor) e coordenação veem; secretaria e professor 403; fora do escopo 404; cada consulta audita `indicadores.consultados` (ids). Página `/painel/escolas/<id>/indicadores/` (com seletor de ano e "Como é calculado") e atalho no painel.
- 22 testes; mutações: 10 mortas (uma exigiu teste novo para escola sem turmas). Não calculados ainda, e listados na página: distorção idade-série (falta idade esperada por etapa) e evolução de aprendizagem (falta métrica).

### Adicionado (Fase 7, passo 3k: disjuntor nas integrações)
- `apps/integracoes/common/disjuntor.py`: após 5 indisponibilidades seguidas (rede, tempo esgotado, 5xx) o circuito abre por 30 s e as chamadas falham na hora (`IntegracaoIndisponivel`, sem tocar a rede); depois passa UMA chamada de prova (meio-aberto) que fecha ou reabre o circuito. 401/403, 4xx e corpo inválido não abrem o circuito e zeram a sequência. Ligado por padrão em `TransporteHttp` (parâmetro `disjuntor`).
- 5 testes; mutações: 7 mortas. Limite: estado por processo (cache compartilhado na Fase 10); cache de respostas e credenciais por rede seguem pendentes.

### Adicionado (Fase 7, passo 3j: aplicativos autorizados)
- `GET /api/v1/perfil/aplicativos/` lista os aplicativos OAuth com acesso ativo na conta (token de acesso válido ou renovação não revogada; só `id` e `nome`, sem `client_id`) e `DELETE /api/v1/perfil/aplicativos/<id>/` revoga tudo daquele app para a conta: apaga os tokens de acesso (o app perde o acesso na hora) e revoga as renovações. Escopo OAuth `perfil`; 404 para app de outra conta, inexistente ou já revogado; contas alheias do mesmo app não são tocadas. Auditoria `aplicativo.revogado` só com ids e contagem.
- `apps/api/aplicativos.py`; 7 testes; mutações: 6 mortas. Limite: ainda sem tela web para isso (só a API); `cleartokens` agendado fica na Fase 10.

### Adicionado (Fase 7, passo 3i: limite de requisições no OAuth)
- `/api/oauth/token/` e `/api/oauth/revoke_token/` passam por `apps/api/limite.py`: janela fixa por IP (`REMOTE_ADDR`) e endpoint, `OAUTH_LIMITE_TOKEN` (padrão 30/min; valor inválido falha alto), 429 `limite_excedido` com `Retry-After` e `no-store`, sem executar a view do OAuth; os endpoints seguem sem CSRF. Suíte de testes usa 1000/min; o limite tem testes próprios.
- 9 testes; mutações: 9 mortas, 1 equivalente (janela na chave: sem ela o TTL do cache faz o mesmo papel). Limites: cache por processo e IP único atrás de proxy (Fase 10); `authorize` sem limite próprio (exige sessão; o login tem limite).

### Adicionado (Fase 7, passo 3h: API do responsável — frequência e calendário)
- `GET .../responsavel/matriculas/<id>/frequencia/?de=&ate=` (registros aula a aula: data, número da aula, disciplina, situação; paginado, mais recente primeiro; filtros de data opcionais) e `GET .../responsavel/matriculas/<id>/calendario/?de=&ate=` (períodos e exceções da rede e da escola da matrícula; intervalo obrigatório de até 400 dias). Só leitura, escopo OAuth `responsavel`, 404 para matrícula de outro estudante, inexistente, vínculo encerrado ou quem não é responsável.
- Nova função `frequencia.services.frequencia_do_responsavel` (autorização por vínculo vigente + auditoria `frequencia.consultada` com ids e perfil, sem nome nem situação). A leitura de frequência por responsável passa a ser rastreável como a do boletim.
- 18 testes; mutações: 10 mortas. Contrato OpenAPI atualizado. Limite: não há totalizador de faltas (o boletim traz as faltas por disciplina); calendário de feriados é só exceção (a regra seg–sex fica em `e_dia_letivo`).

### Adicionado (Fase 7, passo 3g: API do professor — calendário e pendências)
- `GET .../professor/disciplinas/<id>/calendario/?de=&ate=` (períodos do ano letivo e exceções do calendário da rede e da escola da turma no intervalo; datas ISO, no máximo 400 dias; só leitura) e `GET .../professor/pendencias/` (por disciplina onde sou o professor atribuído com vínculo vigente: estudantes ativos sem nota em cada período já iniciado e ainda não fechado, via `pendencias_do_periodo`). A regra de dia letivo (seg–sex, exceto feriado/recesso; dia letivo extra reabre) segue em `e_dia_letivo`; a API devolve só as exceções.
- 15 testes (isolamento por rede e escola, intervalo inválido, fechamento, só minhas disciplinas, só ativos, escopo, 401, 405). Mutações: 7 mortas (uma lacuna de isolamento entre redes achada e coberta). Contrato OpenAPI atualizado. Limite: pendência de frequência e de parecer da Educação Infantil não entram (turma de parecer não gera pendência por disciplina).

### Adicionado (Fase 7, passo 3f: API do professor — parecer, desenvolvimento e conceitos)
- `GET|PUT .../professor/matriculas/<id>/parecer/?periodo=` (parecer geral e desenvolvimento por campo de experiência; campo omitido não muda, texto vazio é recusado; lote tudo-ou-nada chamando `registrar_parecer`/`registrar_desenvolvimento`) e `GET|PUT .../professor/disciplinas/<id>/conceitos/?periodo=&descritor=` (níveis da escala do modelo e conceitos/habilidades lançados; `lancar_conceito`, sem exclusão). Mesmas regras do portal (turma de parecer, período fechado, ano fechado, coordenador só com a chave da rede). Texto só aceita string (número não vira texto). A auditoria continua sem guardar texto, só tamanhos e ids.
- 31 testes (IDOR/BOLA, escopo, 401, CSRF, 405, tudo-ou-nada, texto HTML como dado, coordenador). Mutações: 6 mortas. Contrato OpenAPI atualizado. Falta: planejamento, calendário, pendências; leitura de parecer pelo responsável (decisão da rede).
- Achado: o parecer devolvido pela API é dado pessoal de criança; a resposta sai com `Cache-Control: no-store` e só para administração da escola ou professor da turma (coordenador escreve com a chave, mas não lê).

### Adicionado (Fase 7, passo 3e: API do professor — recuperação e conselho)
- `GET|PUT .../professor/disciplinas/<id>/recuperacao/` (média, resultado calculado, recuperação e `pode_decidir_conselho` por estudante com matrícula ativa; PUT em lote tudo-ou-nada chamando `lancar_recuperacao`, sem exclusão) e `POST .../professor/disciplinas/<id>/conselho/` (`decidir_conselho`: só gestão, justificativa 10–500, uma vez, só sem aprovação por nota). Mesmas regras do portal (ano fechado bloqueia, matrícula da turma). Violação de regra = 400 `validacao`; fora do escopo 404; papel insuficiente 403.
- 20 testes (IDOR/BOLA, escopo, 401, CSRF, 405, tudo-ou-nada, ano fechado, só ativas, faltas no conselho). Mutações: 5 mortas. Contrato OpenAPI atualizado. A justificativa do conselho nunca vai para a auditoria (só ids). Falta: parecer/conceitos, planejamento, calendário, pendências.

### Adicionado (Fase 7, passo 3d: API do professor — avaliações por critério)
- `GET|POST .../professor/disciplinas/<id>/avaliacoes/?periodo=` (lista paginada / cria), `PATCH|DELETE .../professor/avaliacoes/<id>/` (edita; só descrição se já há notas / exclui sem notas), `GET|PUT .../professor/avaliacoes/<id>/notas/` (lote tudo-ou-nada; `valor: null` apaga). Chamam `criar_avaliacao`, `editar_avaliacao`, `excluir_avaliacao` e `lancar_notas_avaliacao` (as mesmas regras do portal: limite de pontos do critério, período fechado, matrícula da turma, chave do coordenador). Regras de negócio violadas voltam como 400 `validacao`; fora do escopo, 404/403. Decimais como texto.
- 30 testes (IDOR/BOLA entre professores e redes, escopo, 401, CSRF, sem cache). Mutações: 4 mortas; 1 equivalente (checagem de acesso repetida em `_grade_de_notas` e no serviço). Contrato OpenAPI atualizado. Falta: recuperação, parecer/conceitos, planejamento, calendário, pendências.

### Adicionado (Fase 7, passo 3c: API do professor — notas diretas)
- `GET .../professor/disciplinas/<id>/lancamento/` (direto ou por critérios, períodos com `fechado`, critérios), `GET|PUT .../disciplinas/<id>/notas/` (notas do período, lote tudo-ou-nada em `transaction.atomic` chamando `lancar_nota`). Mesma autorização do portal (`_exigir_pode_lancar_nota`: professor atribuído, administração, coordenador só com a chave da rede), período fechado bloqueia até a gestão, disciplina por critério recusa lançamento direto, auditoria com ip. Decimais saem como texto (`"8.00"`).
- 30 testes; mutações: 13 mortas; 1 equivalente (limites 0–10 do serializer, repetidos pelo serviço). Contrato OpenAPI atualizado. Falta: avaliações por critério e notas por avaliação, recuperação, parecer/conceitos, planejamento, calendário.

### Adicionado (Fase 7, passo 4: interfaces de integração RH e Merenda)
- `apps/integracoes` (sem modelos): transporte HTTP seguro (HTTPS, credencial só no cabeçalho e fora de log/repr, tempo limite, até 3 tentativas só para GET ou escrita com chave de idempotência, sem redirecionamento, resposta limitada a 1 MB e JSON, `X-Request-Id`); contrato de lotação do RH com lista fechada de campos (salário/CPF derrubam a resposta); agregados de estudantes por turno para a Merenda (só contagens, exige gestão, escopo por escola/rede); clientes e mocks.
- Contratos em `docs/integracoes/rh|merenda/CONTRATO.md` marcados como **proposta** (nenhum endpoint externo existe). O envio ao RH/Merenda não ocorre em lugar algum do núcleo.
- 43 testes (servidor HTTP local programável). Mutações: 19 mortas; 2 equivalentes documentadas (espera entre tentativas; limite de tamanho coberto também pela leitura truncada).

### Adicionado (Fase 7, passo 3b: API do responsável — só leitura)
- `GET /api/v1/responsavel/estudantes/` (matrículas ativas dos estudantes sob responsabilidade vigente) e `GET /api/v1/responsavel/matriculas/<id>/boletim/` (notas por período, média, faltas, resultado, resultado final; parecer geral só com a chave da rede e período fechado; sem desenvolvimento nem parecer por disciplina). Escopo OAuth `responsavel`. Usa `estudantes_do_responsavel` e `boletim_do_responsavel` do portal: 404 para outro estudante, inexistente ou quem não é responsável; leitura auditada (`perfil: responsavel`, ip, sem nome).
- 13 testes (IDOR/BOLA, escopo, 401, conta desativada, vínculo encerrado, somente leitura 405, parecer, auditoria). Mutações: 6 mortas, 1 no-op (campo extra opcional). Contrato OpenAPI atualizado.

### Adicionado (Fase 7, passo 3a: API do professor — frequência)
- `GET /api/v1/professor/disciplinas/` (só onde sou o professor atribuído **e** tenho vínculo de professor vigente), `GET .../disciplinas/<id>/estudantes/` (matrículas ativas da turma; só id da matrícula e nome), `GET|PUT .../disciplinas/<id>/frequencia/` (lê / lança ou corrige, tudo ou nada). Escopo OAuth `professor`. Chamam `obter_grade`/`exigir_pode_lancar`/`registrar_frequencia` do portal: 404 fora da escola, 403 professor de outra disciplina, auditoria com ip. Entrada validada por serializer (data, número 1–20, 1–200 marcações sem repetição).
- 39 testes (IDOR/BOLA, escopos, 401, CSRF na sessão, JSON malformado 400/415, 405, vazamento entre disciplinas e turmas). Mutações: 10 mortas após reforço; 1 equivalente (`max_length=200` do serializer — o serviço repete o limite).
- Contrato `docs/api/openapi-v1.yaml` atualizado. Pendente: avaliações/notas, planejamento, calendário, pendências do professor.

### Adicionado (Fase 7, passo 2: OAuth 2.0 Authorization Code + PKCE)
- `django-oauth-toolkit` 3.4.1 (e transitivas) fixado. Endpoints só `/api/oauth/authorize/`, `/token/`, `/revoke_token/` (introspecção, dispositivo, metadados e telas de aplicativo **não** expostos). Cliente público, PKCE obrigatório e só S256, sem senha/implícito, código 60 s, access token 15 min, refresh 30 dias com rotação e revogação da cadeia no reuso, tokens guardados só como hash, `iss` na resposta (RFC 9207), `redirect_uri` exato (`https`/`aprendix`).
- Tela de autorização em português; **sem MFA verificado não emite código** (redireciona ao MFA). `TokenOAuth` autentica a API; escopos `perfil`/`professor`/`responsavel` restringem (view sem escopo declarado nunca aceita token); conta inativa → 401. Achado e corrigido: as políticas falham fechado sem `is_verified`, então o usuário do token é marcado verificado (MFA exigido na emissão); quem passa a exigir MFA sem dispositivo é barrado no refresh.
- `resetar_mfa` agora também revoga os tokens de aplicativos do usuário (auditoria: `credenciais_de_apps_revogadas`). Comando `registrar_app_movel` (recusa http, curinga e esquemas perigosos). `docs/api/OAUTH.md`. CI `check --deploy` continua limpo.
- 33 testes novos (fluxo, PKCE, MFA, escopos, expiração, revogação, rotação, reuso, hash, comando). Mutações: 19 mortas; 1 equivalente (gate `COMPLIANT_BCP_RFC9700_PKCE_REQUIRED` só muda a severidade do `check --deploy`).

### Adicionado (Fase 7, passo 1: infraestrutura da API v1)
- ADR 010 (proposto): DRF + drf-spectacular, OAuth2 Authorization Code + PKCE, autorização igual à do portal. Dependências novas fixadas em `requirements/base.txt` (DRF 3.18.3, drf-spectacular 0.30.0 e transitivas). **Confirmado:** carregam e geram esquema válido com Django 6.1.4.
- App `apps.api` (sem modelos): `/api/v1/saude/` (pública) e `/api/v1/perfil/` (conta e vínculos vigentes), `/api/v1/esquema/` (OpenAPI, só autenticado). Autenticação de sessão por ora (token OAuth no passo 2); permissão padrão fecha o acesso: sem login 401 com `WWW-Authenticate`, MFA pendente 403 `mfa_pendente`. Erro padrão `{codigo, mensagem, detalhes}` (erros inesperados não vazam detalhe), paginação (`pagina`, `tamanho` máx. 100), `Cache-Control: no-store`, limite de requisições (anônimo 30/min por IP, usuário 120/min; `NUM_PROXIES=0` para o cabeçalho X-Forwarded-For não burlar o limite).
- Contrato versionado em `docs/api/openapi-v1.yaml`; um teste falha se o código mudar o contrato sem atualizar o arquivo.
- 17 testes novos (mutações mortas: proxies, no-store, MFA, vínculos vigentes, 401, tratamento de erro, limite de página, limite de usuário, esquema protegido).
### Corrigido
- Teste de frequência dependia do dia da semana (hoje+3 caía no fim de semana; falhou no CI em 02/12/2026) e outro pulava sozinho em fins de semana: agora usam "hoje" fixo.

### Adicionado (Fase 6, fatia 24: edição de avaliação por critério)
- Novo serviço `editar_avaliacao` (lancamento.py): muda a descrição (1–120 caracteres, sem repetir no critério) e, **somente enquanto a avaliação não tem notas**, a pontuação (positiva; soma das avaliações do critério não pode passar dos pontos do critério). Mesma autorização, prazo/período fechado e trava por disciplina de criar/excluir. Sem mudança = sem escrita nem auditoria; com mudança grava `avaliacao.editada` (antes/depois com descrição e pontos).
- Tela `/disciplinas/<id>/avaliacoes/`: formulário "Salvar" em cada avaliação (campo de pontos só aparece sem notas); ação ausente de descrição no POST significa "não mudar".
- 9 testes novos (998 em PostgreSQL, 984 + 14 ignorados em SQLite).
### Adicionado (Fase 6, fatia 23: períodos personalizados)
- A tela `/anos/<id>/periodos/` ganhou "Períodos personalizados": uma linha por período no formato `Nome - início - fim` (datas dd/mm/aaaa ou aaaa-mm-dd; nome pode conter hífens), repassada a `configurar_periodos(..., "personalizado", ...)`. Ordem, sobreposição, limites do ano letivo, máximo de períodos e recusa com notas lançadas continuam no serviço; erros aparecem como mensagem sem alterar nada. Prazos e recuperação são ajustados depois pelos formulários existentes. Só administrador da rede.
- 15 testes novos (989 em PostgreSQL, 975 + 14 ignorados em SQLite).
### Corrigido (Fase 6, fatia 22: teclado, zoom e outros perfis)
- Verificação no Chromium como **professor** (9 telas) e como **responsável** (painel e boletim), em 375 px e 1280 px: sem erros de console/CSP, rótulos ou overflow. Teclado: o primeiro Tab vai ao "Pular para o conteúdo" (com contorno visível), Enter leva o foco ao `main`, todos os elementos focados têm contorno de pelo menos 2 px e o foco volta ao início depois do último (sem armadilha). Com `prefers-reduced-motion` ativo o CSS responde.
- Reflow com texto a 200% em 320 px: achado e corrigido (grade de cartões com coluna mínima de 15 rem; seis telas com tabela sem contêiner de rolagem). Agora a página não rola de lado no painel nem na turma.
- 22 testes novos (toda tabela em contêiner `rolagem`; CSS de rolagem e de grade) (974 em PostgreSQL, 960 em SQLite).
### Corrigido (Fase 6, fatia 21: verificação em navegador real)
- Primeira verificação no Chromium (Playwright, servidor de teste, 16 telas do portal em 375 px e 1280 px, logado como administrador): sem erros de console nem violações de CSP, sem campos sem rótulo, 1 `h1` e `main` em todas. Problemas achados e corrigidos: (1) rolagem horizontal da página no celular em fechamento, recuperação e modelos (classe CSS inexistente `tabela-rolavel`; célula `so-leitor` absoluta escapava do contêiner de rolagem); (2) alvos de toque menores que 24 px em links de tabela/lista/navegação e em caixas de seleção encolhidas; (3) campos sem `type` sem o estilo de campo; (4) borda de campos e botões com contraste 1,35:1 (mínimo 3:1, WCAG 1.4.11): novo token `--borda-campo` (≥ 4,3:1 nos dois temas); (5) simulador mostrava nomes internos da regra (`substitui_se_maior`) e rótulos ao lado dos campos.
- 23 testes de contraste (texto 4,5:1 e borda de campo 3:1, tema claro e escuro) sobre os tokens do CSS (952 em PostgreSQL, 938 em SQLite).
### Adicionado (Fase 6, fatia 20: personalização pela escola)
- Tela `/escolas/<id>/modelos/?ano=` (GET/POST, CSRF): administrador da rede, superusuário ou **gestor da escola quando a rede ligou `escola_pode_personalizar`** criam, publicam e versionam modelos de avaliação próprios da escola (escola fixada no servidor; etapa/disciplina opcionais). Chave desligada, secretaria, professor: 403; outra escola/rede: 404. As telas `/modelos/<id>/` e `/modelos/<id>/simulador/` passam a aceitar o gestor para modelos da própria escola (modelo da rede continua só do administrador da rede). Link "Modelos de avaliação da escola" na turma, só para quem pode.
- 9 testes novos (929 em PostgreSQL, 915 em SQLite).
### Alterado (Fase 6, fatia 19: coordenador no portal)
- Com a chave `coordenador_pode_lancar` ligada na rede, o coordenador da escola passa a ver a turma e a usar as telas de notas, avaliações por critério, conceitos e recuperação (mesma checagem dos serviços, `_exigir_pode_lancar_nota`). Continua sem frequência, boletim, parecer, fechamento e conselho (403/404; links ocultos). Chave desligada, outra escola ou professor de outra disciplina: sem acesso. A turma mostra o link de frequência só a quem pode registrá-la.
- 7 testes novos (920 em PostgreSQL, 906 em SQLite).
### Adicionado (Fase 6, fatia 18: recuperação e conselho)
- Tela `/disciplinas/<id>/recuperacao/` (GET/POST, CSRF): quem pode lançar nota na disciplina vê média final e resultado de cada estudante ativo e lança a recuperação (tudo ou nada; campo vazio ignorado) via `lancar_recuperacao`; a gestão (e o superusuário) vê, só para estudantes sem aprovação por nota, o formulário de conselho (justificativa de 10 a 500 caracteres) via `decidir_conselho`. Professor que tenta decidir conselho recebe 403; ano fechado e regra sem conselho aparecem como erro. Link "Recuperação" em cada disciplina da turma.
- 8 testes novos (912 em PostgreSQL, 898 em SQLite). A tela usa `exigir_pode_lancar` (como a tela de notas), então o coordenador com a chave da rede ainda não acessa; o serviço já o permitiria.
### Adicionado (Fase 6, fatia 17: fechamento do ano)
- A tela `/turmas/<id>/fechamento/` ganhou **Fechar o ano** (com caixas para declarar evadidas as matrículas canceladas) e **Reabrir o ano** (justificativa de 10 a 500 caracteres), repassando a `fechar_ano`/`reabrir_ano`; com o ano fechado mostra os resultados finais por estudante. Só gestão (403/404 como antes); erros dos serviços (períodos abertos, disciplina sem nota, evadido inválido, id não numérico) aparecem como mensagem. Auditoria nos serviços.
- 5 testes novos (904 em PostgreSQL, 890 em SQLite).
### Adicionado (Fase 6, fatia 16: fechamento de períodos)
- Tela `/turmas/<id>/fechamento/` (GET/POST, CSRF), só gestão da escola, administrador da rede ou superusuário (403 secretaria/professor; 404 fora do escopo): lista os períodos com situação e notas sem lançamento; fechar (pendências exigem a caixa "Fechar mesmo com pendências") e reabrir (justificativa de 10 a 500 caracteres). Regras, prazo, travas e auditoria permanecem em `fechar_periodo`/`reabrir_periodo`. Com o ano fechado a tela vira somente leitura. Link "Fechamento de períodos" na turma só para a gestão.
- 8 testes novos (899 em PostgreSQL, 885 em SQLite). Fechar/reabrir o ano e recuperação/conselho ainda sem tela.
### Adicionado (Fase 6, fatia 15: escopo do modelo por escola e disciplina)
- A tela `/anos/<id>/modelos/` ganhou os campos Escola e Disciplina ao criar um rascunho (vazio = toda a rede/todas as disciplinas) e mostra o escopo na lista. Listas limitadas à rede do ano; escola/disciplina de outra rede, inexistente ou id não numérico dão mensagem de erro (nunca 500). A nova versão mantém o escopo. Regras de escopo e autorização seguem em `criar_modelo`.
- 8 testes novos (891 em PostgreSQL, 877 em SQLite). A personalização pelo gestor da escola (chave `escola_pode_personalizar`) ainda não tem tela: esta tela continua só para o administrador da rede.
### Adicionado (Fase 6, fatia 14: guia de configuração da avaliação)
- Telas `/guia/` e `/guia/<n>/` (somente leitura) com as 7 lições do "Guia de configuração da avaliação escolar" (visão geral, períodos, escalas, modelos e critérios, regra de resultado, publicar/versionar, simular), conteúdo em `apps/portal/guia.py` (dados, sem HTML). Só administrador de rede ou superusuário (403 aos demais); lição inexistente 404; cada lição linka as telas reais da própria rede (sem expor anos de outras redes). Link no painel do administrador.
- 10 testes novos (883 em PostgreSQL, 869 em SQLite). Texto escrito por mim a partir do comportamento atual: precisa de revisão do usuário.
### Adicionado (Fase 6, fatia 13: simulador de cálculo)
- Tela `/modelos/<id>/simulador/` (GET/POST, CSRF), só administrador da rede (403/404): digita notas fictícias por período, recuperação, faltas e carga horária e vê resultado, médias e passo a passo calculados por `avaliar_disciplina` com a regra do modelo (ou o padrão). Não grava nada nem audita. Entradas validadas (0–10, finitas, limites); link "Simular" na lista de modelos.
- 15 testes novos (873 em PostgreSQL, 859 em SQLite). O tutorial das 7 lições ainda não foi escrito.

### Adicionado (Fase 6, fatia 12: auditoria de leitura do boletim)
- `boletim_da_matricula` e `boletim_do_responsavel` gravam `boletim.consultado` (entidade Matricula, escola, contexto com `perfil` equipe/responsável e `estudante_id`; IP via `request` nas telas). Nunca grava nome, notas ou pareceres. Leitura negada (404/403) não gera registro. O relatório da turma ainda não audita leitura.
- 3 testes novos; teste de "leitura não grava nada" ajustado para "só grava a trilha de consulta". 858 em PostgreSQL.

### Adicionado (Fase 6, fatia 11: avaliações por critério)
- Telas `/disciplinas/<id>/avaliacoes/` (criar/excluir avaliação por critério e período) e `/avaliacoes/<id>/notas/` (notas em pontos, tudo ou nada, vírgula decimal, campo vazio não apaga). Só quem pode lançar (professor da disciplina ou coordenador autorizado); 403/404 fora do escopo; disciplina sem modelo de critérios mostra aviso. Regras e auditoria permanecem em `criar_avaliacao`, `excluir_avaliacao` e `lancar_notas_avaliacao`. Link "Avaliações" em cada disciplina da turma.
- 15 testes novos (855 em PostgreSQL, 1 ignorado por fim de semana; 841 em SQLite).

### Adicionado (Fase 6, fatia 10: critérios e regra do modelo)
- Tela `/modelos/<id>/` (GET/POST, CSRF), só administrador da rede (403/404): editar critérios (`nome - pontos`) e a regra de resultado (cálculo da média, pesos, média mínima, recuperação, percentual de faltas, conselho, dependência) de um rascunho; modelo publicado aparece somente leitura. Regras e auditoria em `definir_criterios` e `definir_regra`. A lista de modelos ganhou os links Editar/Ver.
- 16 testes novos (840 em PostgreSQL, 1 ignorado por fim de semana).

### Adicionado (Fase 6, fatia 9: modelos de avaliação)
- Tela `/anos/<id>/modelos/` (GET/POST, CSRF), só administrador da rede (403/404): listar modelos do ano, criar rascunho (nota numérica com critérios `nome - pontos`, conceito/habilidades com escala da rede, parecer), publicar e criar nova versão. Regras e auditoria em `criar_modelo`, `publicar_modelo` e `nova_versao`; modelo de outro ano é 404.
- Corrigido: id não numérico enviado no formulário gerava erro 500 (modelos e escalas); agora vira 404.
- 12 testes novos (824 em PostgreSQL, 1 ignorado por fim de semana).

### Adicionado (Fase 6, fatia 8: escalas)
- Tela `/redes/<id>/escalas/` (GET/POST, CSRF), só administrador da rede (403 com vínculo na rede; 404 fora): criar escala de conceitos ou habilidades (níveis em linhas `SIGLA - descrição`) e substituir níveis; escala usada por modelo publicado aparece travada. Regras e auditoria em `criar_escala` e `substituir_niveis`. Autorização de rede extraída para `_rede_administrada`, usada também pela tela de chaves.
- 13 testes (811 em PostgreSQL, 1 ignorado por fim de semana).

### Adicionado (Fase 6, fatia 7: períodos)
- Tela `/anos/<id>/periodos/` (GET/POST, CSRF), só administrador da rede (403; fora do escopo 404): aplicar divisão pronta (bimestral, trimestral, semestral; recusada se houver notas) e ajustar prazo de lançamento, janela de recuperação e fechamento previsto de cada período. Regras e auditoria seguem em `configurar_periodos` e `ajustar_periodo`. A página de configuração lista os anos letivos com o link.
- 8 testes (798 em PostgreSQL, 1 ignorado por fim de semana).

### Adicionado (Fase 6, fatia 6: configuração da avaliação)
- Tela `/redes/<id>/avaliacao/` (GET/POST, CSRF) para as chaves da rede: coordenador lança nota, escolas personalizam, parecer visível ao responsável e dependência com máximo de disciplinas. Só administrador da rede ou superusuário: 403 para quem tem vínculo na rede sem ser administrador, 404 para quem é de fora. Validação e auditoria no serviço `atualizar_configuracao`. Painel mostra o link só para administradores da rede.
- Corrigido antes de mesclar: a leitura da tela estava aberta a qualquer usuário logado (achado pelos testes de acesso).
- 11 testes (790 em PostgreSQL, 1 ignorado por fim de semana).

### Adicionado (Fase 6, fatia 5: conceitos e habilidades)
- Tela `/disciplinas/<id>/conceitos/` (GET/POST, CSRF): nível por estudante com os níveis da escala do modelo aplicável; modelo de habilidades pede a habilidade (descritor) e a mantém na URL de retorno com codificação correta; tudo ou nada; vazio ignorado. Regras, travas e auditoria em `lancar_conceito`.
- 8 testes (779 em PostgreSQL com 1 ignorado por fim de semana).

### Adicionado (Fase 6, fatia 4: parecer e desenvolvimento)
- Tela `/matriculas/<id>/parecer/` (GET/POST, CSRF): parecer geral e um texto por campo de experiência (BNCC) do período escolhido; tudo ou nada; campo em branco não altera o registrado; texto escapado na tela; regras, travas e auditoria (só tamanhos) seguem nos serviços `registrar_parecer` e `registrar_desenvolvimento`. Acesso só da equipe com relação com a turma (404 caso contrário).
- 10 testes (772 em PostgreSQL com 1 ignorado por ser fim de semana; 757 + 15 ignorados em SQLite).

### Adicionado (Fase 6, fatia 3: lançamento de notas)
- Tela `/disciplinas/<id>/notas/` (GET/POST, CSRF): escolha do período, uma nota por estudante (aceita vírgula), tudo ou nada (uma nota inválida desfaz as demais e preserva o digitado), campo vazio é ignorado (não apaga). Regras, travas de período/prazo e auditoria seguem em `lancar_nota`. Disciplina com modelo por critério mostra aviso e não aceita lançamento direto.
- 15 testes (762 em PostgreSQL; 748 + 14 ignorados em SQLite).

### Adicionado (Fase 6, fatia 2: lançamento de frequência)
- Tela `/disciplinas/<id>/frequencia/` (GET/POST, CSRF): data e número da aula, uma escolha por estudante ativo, mensagem de erro com `role="alert"` e de sucesso com `role="status"`, escolhas preservadas em caso de erro, recarrega o que já foi salvo. Toda regra e a auditoria continuam em `registrar_frequencia`; a tela só repassa. A página da turma lista as disciplinas que a pessoa pode lançar.
- 12 testes (747 em PostgreSQL; 733 + 14 ignorados em SQLite).

### Adicionado (Fase 6, fatia 1: base das telas)
- App `portal` (templates Django, sem JavaScript, compatível com a CSP): layout acessível (pular para o conteúdo, foco visível, tabelas com cabeçalhos, alvos de 44 px, tema claro/escuro, movimento reduzido), painel por perfil (`/painel/`), lista de matrículas da turma (`/turmas/<id>/`), boletim da equipe (`/boletim/<id>/`) e do responsável (`/responsavel/boletim/<id>/`).
- Login passa a levar a `/painel/`. Acesso exige login e MFA verificado; fora do escopo é 404; só GET.
- 13 testes (735 em PostgreSQL; 721 + 14 ignorados em SQLite).

### Adicionado (Avaliação configurável, etapa G, complemento)
- Chave da rede `parecer_visivel_ao_responsavel` (padrão desligada; só administrador da rede; migration 0007). Ligada, o boletim do responsável mostra o parecer geral dos períodos fechados da turma; pareceres por disciplina e desenvolvimento por campo continuam restritos à equipe. Período reaberto esconde o parecer. Decisão do usuário (27/11/2026).
- 12 testes em `test_boletim.py` (722 em PostgreSQL; 708 + 14 ignorados em SQLite).

### Adicionado (Avaliação configurável, etapa G)
- `boletim.py` (somente leitura): `boletim_da_matricula` (equipe: administração e professor da turma; notas por período, média, resultado, faltas, explicação, resultado final gravado, conceitos, pareceres e desenvolvimento), `boletim_do_responsavel` (vínculo vigente e conta ativa; sem pareceres) e `relatorio_da_turma` (gestão; indicadores com definição, fórmula, origem e período).
- 10 testes novos (720 em PostgreSQL).

### Adicionado (Avaliação configurável, etapa F)
- `ParecerDescritivo` (geral da turma ou por disciplina), `RegistroDesenvolvimento` por campo de experiência (BNCC, Educação Infantil) e `ConceitoLancado` (conceito ou habilidade com descritor) com serviços `registrar_parecer`, `registrar_desenvolvimento`, `lancar_conceito` e leitura `registros_da_matricula`.
- Turma é "de parecer" quando o modelo aplicável (disciplina nula) é de modalidade parecer; pendência de período exige parecer geral; `fechar_ano` nessas turmas grava `aprovado` (sem retenção) com explicação, e `transferido` para matrícula transferida.
- Texto normalizado (NFC, sem caracteres de controle), máximo 4000 (parecer) e 2000 (desenvolvimento). A auditoria guarda só tamanhos, ids e sigla, nunca o texto.
- Mesmas travas de período fechado, prazo, ano fechado e papéis (professor da turma, secretaria/gestão, coordenador com a chave). `exigir_lancamento_aberto_turma` serializa com a trava da turma.
- 39 testes novos (710 em PostgreSQL; 696 + 14 ignorados em SQLite).

### Adicionado (Avaliação configurável, etapa E)
- `FechamentoPeriodo` (por turma e período) e serviços `fechar_periodo` (recusa pendências sem confirmação explícita) e `reabrir_periodo` (justificativa 10 a 500, auditada). Período fechado bloqueia nota direta, avaliação por critério e exclusão de avaliação, inclusive para a gestão.
- Prazo de lançamento do período passa a valer: vencido, só gestor e administrador da rede lançam (coordenador, secretaria e professor não).
- `ResultadoFinal` por matrícula (aprovado, aprovado pelo conselho, aprovado com dependência, reprovado, transferido, evadido) com resultado por disciplina, versão do modelo usada e explicação; `fechar_ano` (tudo ou nada: exige todos os períodos fechados e nenhuma disciplina sem nota; evadido só por declaração explícita de matrícula cancelada) e `reabrir_ano` (justificativa; guarda o resultado anterior na auditoria, só por id).
- Ano fechado trava recuperação e conselho; trava por turma (`select_for_update`) serializa fechamento e lançamento.
- 27 testes novos (671 em PostgreSQL; 658 + 13 ignorados em SQLite).

### Adicionado (Avaliação configurável, etapa D)
- `RegraResultado` por modelo (imutável ao publicar; publicar sem regra grava o padrão explícito): fórmula da média (simples, ponderada por período, maior nota), média mínima, recuperação final (nenhuma, substitui se maior, média das duas), percentual de faltas, conselho permitido e se a disciplina admite dependência. Sem expressões livres.
- Motor puro em `regras.py` (`avaliar_disciplina`, `resultado_do_ano`) com explicação passo a passo; `calcular_resultado` usa a regra do modelo aplicável (padrão confirmado quando não há modelo) e devolve `explicacao`.
- `resultado_do_ano_da_matricula` (leitura): aprovado, aprovado pelo conselho, aprovado com dependência (se a rede habilitou e dentro do máximo), reprovado, incompleto; matrícula transferida devolve `transferido`.
- Conselho é recusado quando a regra não o permite; `nova_versao` copia a regra.
- 77 testes novos (644 em PostgreSQL; 633 + 11 ignorados em SQLite).

### Adicionado (Avaliação configurável, etapa C)
- `Avaliacao` (atividade num critério, disciplina da turma e período) e `NotaAvaliacao`; serviços `criar_avaliacao`, `lancar_notas_avaliacao` (tudo ou nada; `None` apaga) e `excluir_avaliacao` (só sem notas).
- A nota do período (`Nota`) é calculada no servidor: soma dos pontos, proporcional à pontuação total do modelo, escala 0 a 10, arredondamento comercial. Recalcula ao corrigir ou apagar; audita `nota.calculada`/`nota.removida` com antes/depois.
- A soma das avaliações de um critério (por disciplina e período) nunca passa do critério; um período não mistura versões do modelo; lançamento direto de nota é recusado quando a disciplina tem modelo de nota numérica (recuperação continua direta).
- 52 testes novos (567 no total em PostgreSQL; 556 + 11 ignorados em SQLite), incluindo corrida real de criação e de lançamento.

### Adicionado (Avaliação configurável, etapa B)
- Chaves por rede (`ConfiguracaoAvaliacao`): coordenador pode lançar notas, escola pode personalizar modelos, dependência habilitada com máximo de disciplinas (1 a 20). Sem registro valem os padrões (tudo desligado). Só o administrador da rede altera; auditado com antes/depois.
- Coordenador com a chave ligada lança nota e recuperação (nunca conselho, frequência ou matrícula); a chave vale só para a escola/rede do próprio coordenador.
- Escalas de conceito/habilidade por rede (`EscalaAvaliativa`, `NivelEscala`), imutáveis depois de usadas por modelo publicado.
- `ModeloAvaliacao` (nota numérica com critérios que somam o total, conceito, parecer, habilidades), por rede/escola/etapa/disciplina, versionado e imutável depois de publicado; nova versão substitui a anterior sem alterá-la; `modelo_aplicavel` resolve disciplina > etapa > escola > rede.
- 87 testes novos (515 no total em PostgreSQL). Os testes acharam e corrigiram: limite de dependência vazio aceito pelo banco e escopo "sem escola/etapa" ignorado na escolha do modelo.

### Adicionado (Avaliação configurável, etapa A)
- Períodos letivos configuráveis: modelos bimestral, trimestral, semestral e personalizado (1 a 12 períodos), com datas de prazo de lançamento, recuperação e fechamento previsto; `configurar_periodos` (somente administrador da rede, recusa troca se houver notas) e `ajustar_periodo` (com notas, só datas operacionais); ambos auditados com antes/depois.
- Novo papel `coordenador` (administrativo, exige MFA). Nesta etapa não lança notas, frequência nem matrícula; a chave para habilitar lançamento pelo coordenador virá na etapa B.
- 40 testes novos (428 no total em PostgreSQL; 421 + 7 ignorados em SQLite).

### Alterado
- Superusuário ativo passa a acessar qualquer escola, com auditoria de acesso privilegiado (substitui a regra anterior).

### Adicionado (Fase 5, quinta fatia)
- `responsaveis`: responsável, vínculo com estudante (período, parentesco), associação de conta de acesso (só gestor/admin) e escopo do responsável; 26 testes novos (388 no total).

### Adicionado (Fase 5, quarta fatia)
- `avaliacao`: períodos letivos configuráveis, notas (0 a 10), recuperação final, decisão de conselho, regras puras de resultado (média, recuperação, faltas, conselho) e serviços auditados; 94 testes novos (362 no total).

### Adicionado (Fase 5, terceira fatia)
- Calendário letivo (`EventoCalendario`: feriado, recesso, dia letivo extra; por rede ou escola), `e_dia_letivo`, serviços `atribuir_professor` e `criar_evento`; frequência recusa dias não letivos; 18 testes novos (286 no total).

### Adicionado (Fase 5, segunda fatia)
- Disciplinas e grade (`TurmaDisciplina` com professor atribuído) e `frequencia` (aula, registro por matrícula, serviço `registrar_frequencia`); 50 testes novos (268 no total).

### Adicionado (Fase 5, primeira fatia)
- `estrutura_academica` (ano letivo, etapa, turma), `estudantes` (dados mínimos) e `matriculas` (situação única, vagas, serviços `matricular` e `encerrar_matricula`), com auditoria, restrições no banco e 45 testes (218 no total), incluindo concorrência em PostgreSQL.

### Adicionado (Fase 4, quarta fatia)
- Content Security Policy restritiva (sem script/estilo inline) e comando `resetar_mfa --email ... --motivo ...` (remove dispositivos, encerra sessões, audita); 7 testes novos (173 no total).

### Adicionado (Fase 4, terceira fatia)
- MFA TOTP (django-otp, segno): obrigatório para superusuário, staff e papéis administrativos; códigos de recuperação; admin do Django exige MFA; políticas e API falham fechadas; 54 testes novos (166 no total).

### Adicionado
- Teste que exige banco PostgreSQL em UTF-8 e 17 testes do superusuário.

### Adicionado (Fase 4, segunda fatia)
- Login e logout, limite de tentativas por e-mail e IP, auditoria de login, comando `limpar_tentativas_login` e 26 testes.

### Adicionado (Fase 4, primeira fatia)
- `identidade`: usuário customizado com login por e-mail.
- `instituicoes`: rede, escola, vínculos com papel/escopo/vigência e camada de políticas de acesso.
- `auditoria`: trilha append-only com gatilho no PostgreSQL.
- Endpoints provisórios de escolas e 69 testes (IDOR/BOLA, escalada, CSRF, auditoria).

### Adicionado (Fase 3)
- Estrutura inicial do projeto Django, settings por ambiente e endpoints de saúde.
- Leitura de configuração por variáveis de ambiente, com falha ao iniciar quando faltam segredos em produção.
- Docker Compose com PostgreSQL e Dockerfile sem root.
- CI com lint, testes em PostgreSQL, verificação de implantação, auditoria de dependências e varredura de segredos.
- Documentação base, ADRs propostos e auditoria do projeto antigo.
