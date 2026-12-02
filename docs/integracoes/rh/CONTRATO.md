# Contrato RH → Aprendix (lotação) — PROPOSTA

**Estado:** proposta. **O RH ainda não publica API; nenhum endpoint abaixo existe.** O Aprendix tem
cliente, validador e mock prontos (`apps/integracoes/rh/`). Ajustar este documento junto com o
time do RH antes de qualquer chamada real.

**Fonte oficial:** o RH, para lotação e vínculo. O Aprendix guarda apenas o cadastro pedagógico.
Nada de salário, contrato, CPF, folha: um campo fora da lista derruba a resposta inteira.

## `GET /v1/lotacoes?escola_inep=<código>`

Resposta `200 application/json`:

```json
{"lotacoes": [{"id_externo": "srv-1", "escola_inep": "12345678",
               "inicio": "2026-02-01", "fim": null, "situacao": "ativa"}]}
```

`situacao`: `ativa | afastada | encerrada`. Datas ISO. Até 5000 itens, 1 MB.

## Segurança e resiliência (comuns, testadas)

HTTPS obrigatório; `Authorization: Bearer <credencial de serviço>` (variável de ambiente, rotacionável,
nunca em log); `X-Request-Id` em toda chamada; tempo limite 3 s de conexão e 10 s de leitura; até 3
tentativas só para `GET` ou escrita com `Idempotency-Key`; 4xx não repete; 401/403 gera erro próprio
(rotacionar credencial); redirecionamentos recusados; resposta que não é JSON ou excede o tamanho é
recusada. Indisponibilidade levanta `IntegracaoIndisponivel` e **nenhuma operação acadêmica depende
da chamada**.

## Decisões

- Os dados recebidos **não criam nem alteram `Vinculo`** (autorização) automaticamente: seriam
  usados, no futuro, para conferência e sugestão à gestão. Decisão a confirmar com o responsável.
- O mapeamento escola↔INEP usa `Escola.codigo_inep` (opcional hoje).
