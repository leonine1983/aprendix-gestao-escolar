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

Contratos (propostas): `docs/integracoes/rh/CONTRATO.md` e `docs/integracoes/merenda/CONTRATO.md`.

## Implementação (Fase 7, passo 4)
`apps/integracoes/` (sem modelos): `common/transporte.py` + `common/disjuntor.py` (HTTPS, disjuntor: 5 falhas seguidas abrem 30 s e uma chamada de prova reabre, credencial só no cabeçalho, tempo limite, tentativas limitadas, idempotência, sem redirecionamento, limite de tamanho, id de requisição), `rh/` (contrato com lista fechada de campos, cliente, mock), `merenda/` (agregados por turno só com contagens, cliente idempotente, mock). **Nenhuma chamada real é feita**: os sistemas externos não têm API. Falta: cache com política de atualização, agendamento do envio, configuração por rede das credenciais, telas de conferência.
