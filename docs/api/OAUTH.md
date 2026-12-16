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

## Limite de requisições

`/api/oauth/token/` e `/api/oauth/revoke_token/` têm limite próprio por IP (`REMOTE_ADDR`, sem
confiar em cabeçalhos) e por endpoint, em janela fixa: `OAUTH_LIMITE_TOKEN` (padrão `30/min`;
formato `quantidade/sec|min|hour`; valor inválido falha alto). Acima do limite a resposta é 429
`{codigo: "limite_excedido"}` com `Retry-After`, e a view do OAuth nem executa. O contador usa o
cache do Django: por processo com `LocMemCache`; em produção com vários processos é preciso cache
compartilhado, e atrás de proxy todos compartilham o IP até a configuração de proxy confiável
(ambos na Fase 10). O `authorize` não ganhou limite próprio: exige sessão já autenticada, e o
login tem o seu.

## Pendências conhecidas


Sem tela web para a pessoa revogar aplicativos (a API `GET/DELETE /api/v1/perfil/aplicativos/` existe); limpeza periódica de tokens expirados (`cleartokens`, Fase 10); sem teste com app real.

## Aplicativos autorizados

`GET /api/v1/perfil/aplicativos/` lista os apps com acesso ativo; `DELETE /api/v1/perfil/aplicativos/<id>/` revoga o acesso (apaga tokens de acesso e revoga renovações do app para a conta). Escopo `perfil`; app de outra conta é 404.

## Renovação simultânea
Se dois pedidos renovam o mesmo `refresh_token` ao mesmo tempo, o servidor trata como reuso: no máximo um recebe 200, os outros `400 {"error": "invalid_grant"}`, e a cadeia inteira pode ser revogada (inclusive os tokens do pedido que recebeu 200). **O aplicativo deve fazer uma renovação por vez** (fila ou trava local) e, diante de `invalid_grant`, refazer o login.

O token é relido sob trava na mesma transação que grava os novos (`apps/api/oauth.py`). Sem isso, a biblioteca emitia sessão nova para um token revogado entre a validação e a gravação (outra renovação, detecção de reuso ou revogação do aplicativo).
