# Integrações

RH e Merenda Escolar são sistemas **independentes**. Não há tabelas compartilhadas, `ForeignKey` para modelos externos, nem importação de código entre eles.

**Nenhum endpoint externo existe hoje.** Os contratos abaixo são propostas. Até os sistemas externos publicarem APIs, o Aprendix usará uma interface e um mock para testes.

| Informação | Fonte oficial | Sentido | Dados trafegados |
|---|---|---|---|
| Lotação e disponibilidade do profissional | RH | RH → Aprendix | Identificador externo, escola, período, situação. Sem salário nem contrato |
| Cadastro pedagógico do profissional | Aprendix | Aprendix → RH (opcional) | Formação e habilitações, se o RH precisar |
| Estudantes por escola e turno | Aprendix | Aprendix → Merenda | Somente agregados, sem nomes nem documentos |

## Requisitos comuns

API versionada (`/api/v1/`); autenticação entre serviços com credenciais rotacionáveis; TLS; timeout e retry limitado; idempotência por chave; log com id de requisição; validação de payload; tratamento de indisponibilidade. A falha de um sistema externo não pode derrubar o núcleo acadêmico: dados externos entram por fila ou cache com política de atualização explícita, nunca dentro de uma operação crítica.

Contratos detalhados irão para `docs/integracoes/rh/` e `docs/integracoes/merenda/` na Fase 7.
