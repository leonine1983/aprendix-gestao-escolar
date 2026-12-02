# Autenticação de aplicativos (OAuth 2.0 + PKCE)

Estado: implementado e testado em ambiente de teste. **Não verificado:** app móvel real, nem o
fluxo no navegador do sistema de um celular. Decisão: `docs/architecture/ADR-010-api-v1.md`.

## Fluxo (cliente público, sem segredo no app)

1. O app gera `code_verifier` (43–128 caracteres aleatórios) e `code_challenge = BASE64URL(SHA256(verifier))`.
2. Abre no **navegador do sistema** (nunca em WebView):
   `GET /api/oauth/authorize/?client_id=…&response_type=code&redirect_uri=…&scope=perfil professor&state=…&code_challenge=…&code_challenge_method=S256`
3. A pessoa entra com e-mail e senha e, se o perfil exige, **código MFA** (mesmo login do site). Sem MFA verificado nenhum código é emitido.
4. Autoriza; o navegador volta para `redirect_uri?code=…&state=…&iss=…` (confira `state` e `iss`).
5. `POST /api/oauth/token/` (form): `grant_type=authorization_code`, `code`, `redirect_uri`, `client_id`, `code_verifier`.
6. Resposta: `access_token` (15 min), `refresh_token` (30 dias, **gira a cada uso**), `scope`.
7. Chamadas: `Authorization: Bearer <access_token>`. Renovar: `grant_type=refresh_token`. Usar de novo um refresh antigo **revoga toda a cadeia** (sinal de roubo): o usuário precisa entrar outra vez.
8. Sair: `POST /api/oauth/revoke_token/` com `token` e `client_id`.

## Regras

- Só `S256`; sem PKCE, sem `plain`, sem concessão de senha, sem fluxo implícito.
- Código de autorização vale 60 s e uma única vez. `redirect_uri` deve ser **idêntico** ao cadastrado (`https://` ou `aprendix://`, sem curinga).
- Escopos: `perfil`, `professor`, `responsavel`. O escopo **restringe**; o que a pessoa vê continua definido pelos vínculos (404 fora do escopo, 403 papel insuficiente).
- Tokens ficam no banco só como hash. No celular: Keychain (iOS) / Keystore (Android); nunca em preferências simples nem em log.
- Quem passa a exigir MFA depois de receber o token e não tem dispositivo é barrado no refresh. `resetar_mfa` revoga os tokens do usuário.

## Cadastrar um aplicativo

```
python manage.py registrar_app_movel --nome "Aprendix Professor" --redirect-uri aprendix://oauth/retorno
```
Imprime o `client_id`. Não há tela de cadastro (reduz superfície).

## Pendências conhecidas

Limite de tentativas no endpoint de token (hoje só o cache por processo da API; o endpoint do
toolkit não passa pelo limitador do DRF); lista de aplicativos/sessões autorizados para a pessoa
revogar; limpeza periódica de tokens expirados (`cleartokens`, Fase 10); sem teste com app real.
