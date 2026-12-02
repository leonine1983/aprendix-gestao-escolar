# ADR 010 — API v1: framework, autenticação e autorização

Estado: **Proposto** (aguarda revisão do responsável). Detalha o ADR 004.
Implementação: passo 1 (infraestrutura) e passo 2 (OAuth/PKCE com django-oauth-toolkit 3.4.1, ver `docs/api/OAUTH.md`) feitos e testados.
Data: 2026-12-02.

## Contexto

A Fase 7 expõe o núcleo acadêmico a aplicativos Android/iOS. O portal web já
resolve autorização por `Vinculo` (404 fora do escopo, 403 papel insuficiente),
MFA fail-closed e auditoria append-only. A API **não pode** reimplementar essas
regras: precisa chamar os mesmos serviços (`apps/*/services`, `selectors`).

## Decisão proposta

1. **Framework:** Django REST Framework + drf-spectacular (OpenAPI 3).
   Alternativa descartada: views Django puras com serialização manual — mais
   código próprio para paginação, throttling, validação e schema, justamente as
   partes onde erros de segurança aparecem.
2. **Versionamento:** prefixo `/api/v1/`. Mudança incompatível cria `/api/v2/`;
   v1 recebe só adições compatíveis.
3. **Autenticação de apps:** OAuth 2.0 Authorization Code + **PKCE** (RFC 7636,
   RFC 8252) via navegador do sistema, reaproveitando o login web com MFA.
   Biblioteca candidata: django-oauth-toolkit. Access token curto (≈15 min),
   refresh token com rotação e detecção de reuso, revogação por dispositivo.
   Sem token fixo de longa duração; sem senha trafegando pelo app.
4. **Autorização:** toda view da API obtém o escopo pelas mesmas funções do
   portal (por papel e `Vinculo`). Objeto fora do escopo → 404; papel
   insuficiente → 403. Nenhum ID do cliente é confiável.
5. **Escopos OAuth** por papel (`professor`, `responsavel`, futuramente
   `aluno`): o escopo do token **restringe**, nunca amplia o que o `Vinculo`
   permite.
6. **Contrato:** paginação obrigatória em listas, filtros por whitelist,
   erros padronizados (`codigo`, `mensagem`, `detalhes`), throttling por
   usuário e por IP, sem campos além do necessário (minimização LGPD).
7. **Auditoria:** gravações usam os mesmos serviços (auditam como no portal);
   leituras de dado sensível auditadas (como `boletim.consultado`).
8. **Sem SPA e sem mudar o portal:** a API é interface adicional; o portal
   continua em templates.

## Ordem de implementação

1. Infra: DRF, esquema OpenAPI, erro padronizado, throttling, testes de
   contrato — endpoint `/api/v1/saude/` e `/api/v1/perfil/`.
2. Autenticação (OAuth/PKCE) com testes: expiração, rotação, revogação, MFA.
3. Professor: turmas, estudantes autorizados, frequência, avaliações, notas.
4. Responsável: estudantes vinculados, boletim, frequência (parecer só se a
   rede habilitar).
5. Aluno: **bloqueado** até o responsável pelo projeto decidir contas de aluno.

## Riscos e pontos não verificados

- Compatibilidade de DRF 3.18, drf-spectacular 0.30 e django-oauth-toolkit 3.4.1 com
  Django 6.1.3: **confirmada** pela suíte (fluxo completo, esquema OpenAPI válido, migrations).
- Integração OAuth + MFA: **confirmada em teste** (sem MFA verificado não há código; token de
  administrador funciona sem sessão). Achado: as políticas falham fechado sem `is_verified`, então
  o usuário autenticado por token é marcado como verificado (MFA exigido na emissão).
- Apps móveis reais não existem; fluxo PKCE só testável por testes automatizados.

## Consequências

Três dependências novas (superfície de ataque e manutenção) em troca de
menos código de segurança próprio. Se a verificação de compatibilidade
falhar, revisar este ADR antes de seguir.
