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

## Decisões que dependem do domínio

`SECURE_HSTS_INCLUDE_SUBDOMAINS` (variável `SECURE_HSTS_INCLUDE_SUBDOMAINS`, padrão `false`) e preload ficam desligados até o domínio de implantação ser definido. Os avisos `security.W005` e `security.W021` do `check --deploy` estão silenciados de propósito por esse motivo. Ligar HSTS em subdomínios sem certeza pode tirar do ar outros serviços do mesmo domínio.

## Ainda não existe (planejado, Fase 4 em diante)

- Autenticação de usuários, MFA para perfis administrativos, limite de tentativas, recuperação segura de senha.
- Autorização por papel e escopo, e testes de IDOR/BOLA.
- Trilha de auditoria.
- Content Security Policy.
- Política de upload de arquivos.
- Proteção de dados conforme a LGPD (retenção, exportação, anonimização).
- Backup com restauração comprovada.

## Regras

- Nunca versionar segredos, `.env`, chaves `.pem` ou dados reais. O `.gitignore` bloqueia os padrões comuns; o CI varre o repositório.
- Se um segredo for versionado por engano, tratá-lo como comprometido e rotacioná-lo: apagar o arquivo não basta.
- Nenhum dado real de alunos em testes, fixtures ou demonstrações.
