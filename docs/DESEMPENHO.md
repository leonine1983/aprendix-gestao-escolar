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
- (Resolvido no passo 5) `GET /api/v1/professor/pendencias/` agora usa `pendencias_em_lote`.
- Boletim, fechamento e telas de notas ficam constantes em consultas, mas cada uma ainda faz de 14 a 58 consultas; nenhuma foi otimizada além de remover o N+1.

## Tempo de resposta e `EXPLAIN` (Fase 9, passo 6)
Método: `scripts/semear_perf.py` (rede fictícia: 10 escolas, 80 turmas, 2.400 matrículas, 16.000 aulas, **478.000 registros de frequência**, 20.900 notas) num banco PostgreSQL 16 descartável e `scripts/medir_desempenho.py` (cliente de teste do Django, 1 requisição por vez, 5 repetições após aquecimento; sem rede, sem servidor web, sem concorrência). Máquina de desenvolvimento compartilhada: use como ordem de grandeza, não como garantia.

| Cenário | Consultas | Mediana (ms) |
|---|---|---|
| Painel (admin da rede / gestor / professor) | 20 | 31–32 |
| Página da turma | 58 | 86 |
| Boletim | 55 | 70 |
| Fechamento do período | 30 | 37 |
| Indicadores da escola | 17 | 36 |
| Frequência / notas / recuperação (professor) | 13 / 14 / 21 | 27 / 20 / 33 |
| API disciplinas / pendências / estudantes | 7 / 12 / 12 | 13 / 22 / 20 |

Leitura do `EXPLAIN (ANALYZE, BUFFERS)` das 8 consultas mais lentas: nenhuma varredura sequencial em tabela grande (frequência, notas); os `Seq Scan` vistos são em tabelas de dezenas de linhas (turma, grade, vínculo), onde o planejador acerta em preferir varredura. A mais lenta (~11 ms) é a agregação de faltas por turma dos indicadores (47.800 linhas lidas); cresce linearmente com o volume de frequência. **Nenhum índice foi criado**: não houve consulta lenta que um índice resolvesse, e índice sem prova só custa escrita.

## NÃO verificado
- Carga com muitos usuários simultâneos, servidor web real (gunicorn, rede, TLS), uso de memória, banco maior que o acima (milhões de linhas de frequência; milhares de escolas): os indicadores calculam na hora, sem cache, e a agregação de frequência deve ser a primeira a pesar (ponto de partida: pré-agregar por turma/dia ou cachear com política de atualização).
- Planos podem mudar com estatísticas e tamanhos de produção; refazer a medição em ambiente parecido com o de produção (Fase 10).

## Atualização: pendências do professor
O único cenário que crescia com turmas (`api_prof_pendencias`) passou a consultas constantes (`pendencias_em_lote`). Continua NÃO medido: tempo real, carga, `EXPLAIN`.

