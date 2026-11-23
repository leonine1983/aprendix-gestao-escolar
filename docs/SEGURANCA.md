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

**Risco:** conta de superusuário comprometida = acesso a tudo. MFA obrigatório e poucos superusuários são requisitos antes da produção.

## Decisões que dependem do domínio

`SECURE_HSTS_INCLUDE_SUBDOMAINS` (variável `SECURE_HSTS_INCLUDE_SUBDOMAINS`, padrão `false`) e preload ficam desligados até o domínio de implantação ser definido. Os avisos `security.W005` e `security.W021` do `check --deploy` estão silenciados de propósito por esse motivo. Ligar HSTS em subdomínios sem certeza pode tirar do ar outros serviços do mesmo domínio.

## Ainda não existe (planejado, Fase 4 em diante)

- **MFA obrigatório para superusuários e administradores** e recuperação segura de senha por e-mail (restante da Fase 4).
- Configuração de proxy confiável: sem ela, o limite por IP é inseguro em produção (ver STATUS_GERAL).
- Papel de banco sem UPDATE/DELETE na auditoria e invariantes entre tabelas no banco (Fase 10 / próxima fatia).
- Limite de requisições nos endpoints.
- Content Security Policy.
- Política de upload de arquivos.
- Proteção de dados conforme a LGPD (retenção, exportação, anonimização).
- Backup com restauração comprovada.

## Regras

- Nunca versionar segredos, `.env`, chaves `.pem` ou dados reais. O `.gitignore` bloqueia os padrões comuns; o CI varre o repositório.
- Se um segredo for versionado por engano, tratá-lo como comprometido e rotacioná-lo: apagar o arquivo não basta.
- Nenhum dado real de alunos em testes, fixtures ou demonstrações.
