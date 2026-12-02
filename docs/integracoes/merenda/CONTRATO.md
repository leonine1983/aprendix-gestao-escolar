# Contrato Aprendix → Merenda (estudantes por turno) — PROPOSTA

**Estado:** proposta. **A Merenda ainda não publica API; o endpoint abaixo não existe.** Cliente,
validação e mock prontos (`apps/integracoes/merenda/`).

**Fonte oficial:** o Aprendix, para matrículas. A Merenda recebe só contagens.

## `PUT /v1/estudantes-por-turno` (idempotente)

```json
{"escola_inep": "12345678", "ano_letivo": 2026,
 "turnos": [{"turno": "matutino", "estudantes": 120}]}
```

Estudantes com matrícula **ativa** na escola e ano letivo, por turno da turma. **Sem nomes, sem
documentos, sem identificadores de estudante.** Qualquer campo além do contrato é recusado antes
de sair do Aprendix; escola sem INEP não é enviada. Cabeçalho `Idempotency-Key` = SHA-256 do
conteúdo canônico: reenviar o mesmo conteúdo após falha não duplica.

Gerar o agregado exige papel de gestão na escola (`agregados_da_escola`). Segurança e resiliência:
as mesmas de `docs/integracoes/rh/CONTRATO.md`.
