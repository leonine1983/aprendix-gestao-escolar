# Desempenho e escala

Princípio do projeto: **medir antes de otimizar**. Esta página registra o que foi medido, o que foi corrigido e o que **não** foi verificado.

## Como medir
- `python manage.py semear_demo --escolas 3 --turmas 4 --estudantes 30` cria uma rede **fictícia** (só com `DEBUG` ligado; nunca apaga nem altera dados existentes; `--senha` opcional, só local). Tudo é inventado e reproduzível por `--semente`. Grava direto no banco, sem passar pelos serviços, então **não gera trilha de auditoria**.
- `tests/test_desempenho.py` mede o **número de consultas SQL** (determinístico) de telas, APIs e serviços em três tamanhos (base; mais estudantes; mais escolas e turmas) e exige o mesmo número. Cada cenário falha se houver N+1.

## Achados e correções (Fase 9, passo 1)
| Cenário | Antes (6 → 30 estudantes, 2 → 4 turmas) | Depois |
|---|---|---|
| Recuperação (tela e API) | 41 → **161** consultas (4 por estudante) | 21 → 21 |
| Painel do professor / gestor | 33 → 41 / 31 → 37 (por turma) | 20 → 20 |
| Página da turma | 65 → 73 (calculava todas as turmas para checar uma) | 58 → 58 |
| Relatório da turma (gestão) | por estudante × disciplina | constante |

Causas: `calcular_resultado` por estudante (agora `calcular_resultados_da_grade`, 4 consultas fixas, igualdade com a versão individual testada); filtro de turmas da equipe com consultas por turma (agora por lote e por escola, `papeis_por_escola`); verificação de uma turma via lista de todas (agora `turma_da_equipe`).

## Conhecido e pendente
- `GET /api/v1/professor/pendencias/` faz uma rodada de consultas por turma × período (cresce com as turmas do professor, não com estudantes). Marcado `xfail(strict)` no teste: ele avisa quando for corrigido.
- Boletim, fechamento e telas de notas ficam constantes em consultas, mas cada uma ainda faz de 14 a 58 consultas; nenhuma foi otimizada além de remover o N+1.

## NÃO verificado
- **Tempo de resposta real** (ms), uso de memória, carga com muitos usuários simultâneos e tamanho de rede real (milhares de escolas): só contagem de consultas foi medida, em banco local pequeno.
- Índices: nenhuma análise de `EXPLAIN` foi feita; só existem os índices das constraints e do modelo.
- Frequência em grande volume (milhões de linhas): sem teste; os indicadores calculam na hora, sem cache.

## Atualização: pendências do professor
O único cenário que crescia com turmas (`api_prof_pendencias`) passou a consultas constantes (`pendencias_em_lote`). Continua NÃO medido: tempo real, carga, `EXPLAIN`.

