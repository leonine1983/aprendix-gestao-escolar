# Arquitetura

Monólito modular Django. Núcleo acadêmico com limites claros; RH e Merenda fora, por API.

## Estrutura do repositório

```
config/            settings por ambiente (base, dev, test, prod), urls, health, env
apps/              módulos de domínio (a partir da Fase 4; só com responsabilidade real)
tests/             testes
docs/              documentação e ADRs
requirements/      dependências fixadas (base, dev)
```

## Implementado até agora

`auditoria` → `identidade` → `instituicoes` (ordem de importação: `identidade` e `instituicoes` usam `auditoria`, nunca o contrário). Cada módulo com `models`, `services`, `policies` (em `instituicoes`), `views` finas e `migrations` versionadas.

## Módulos planejados (ordem de dependência)

Cada módulo só importa os anteriores, o que evita ciclos.

1. `auditoria`
2. `identidade`
3. `instituicoes`
4. `estudantes`, `profissionais_escolares`
5. `estrutura_academica`, `calendario`
6. `matriculas`
7. `frequencia`, `avaliacao`, depois `historico`
8. `planejamento_pedagogico`, `comunicacao`, `notificacoes`
9. `portais` e `api/v1`
10. `integracoes/rh`, `integracoes/merenda`

## Padrão interno de cada módulo

`models` (dados e restrições no banco), `services` (casos de uso com `transaction.atomic`), `selectors` (consultas), `policies` (quem pode o quê), `tests`. Views e serializers ficam finos. Sinais não são usados em fluxos críticos.

## Isolamento por escola

Toda tabela de dados escolares carrega `escola_id` (e `rede_id` quando couber). O acesso passa por uma camada única de políticas. O identificador vindo do cliente nunca prova permissão: o objeto é resolvido dentro do escopo do usuário e fora dele a resposta é 404.

O desenho detalhado (mapa de modelos antigos para novos, restrições de banco, papéis) está no documento da Fase 2 e será espelhado aqui quando for aprovado.
