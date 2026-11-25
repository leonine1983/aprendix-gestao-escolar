# Regras de avaliação extraídas do sistema antigo (para confirmação)

**Status (atualizado 24/11/2026): 4 decisões confirmadas pelo responsável** (média simples com período sem nota ignorado e mínimo 5,0; recuperação substitui a média se maior; conselho muda só o resultado, com papel e justificativa; faltas >= 25% por disciplina). **Seguem pendentes:** períodos (quantidade/nomes), pesos da nota do período (50/20/15/15), estados finais do ano, parecer descritivo na educação infantil, falta justificada e unidade da carga horária (hipóteses no código). Texto original: Extraído por leitura estática de `gestao_escolar/models.py` (`GestaoTurmas`), `modulo_professor/models.py` (`ComposicaoNotas`) e das views de recuperação e conselho. Nada foi executado no sistema antigo. Nenhuma destas regras será implementada sem confirmação.

## 1. O que o sistema antigo faz (Confirmado por leitura do código)

| Tema | Regra encontrada | Onde |
|---|---|---|
| Períodos | "Trimestres" cadastrados por ano letivo, mais um período marcado `final` | `Trimestre` |
| Nota do período | `prova*0,50 + trabalho*0,20 + participação*0,15 + tarefas*0,15`; campo vazio conta como zero; arredondada a 2 casas | `ComposicaoNotas.calcular_nota_final` |
| Prova paralela | Se maior que a nota calculada, **substitui** a nota do período | `ComposicaoNotas.save` |
| Média final da disciplina | **Média aritmética simples** das notas dos trimestres não finais com nota lançada (período sem nota é ignorado, não vira zero) | `GestaoTurmas.save` |
| Aprovação por média | Aprovado só se **todas** as disciplinas têm média final >= 5,00 | `GestaoTurmas.save` |
| Recuperação final | Nota de 0 a 10 por disciplina. "Aprovado na recuperação" se **todas** as notas lançadas >= 5; "reprovado" se alguma < 5; "não foi" se nenhuma | `createNotasRecuperaUpdate` |
| Conselho de classe | Para disciplina com média final < 5: guarda a média anterior, marca conselho e **fixa a média em 5,0** | `AprovaConselho` |
| Reprovação por faltas | Faltas somadas na disciplina >= **25% da carga horária anual** da disciplina na turma | `GestaoTurmas.save` |
| Escala | 0 a 10, duas casas decimais | campos `Decimal(5,2)` e validador de 10,00 |

## 2. Problemas e ambiguidades (Confirmado/Provável)

1. A recuperação final **não entra** no cálculo da média final: é guardada e só muda uma flag da matrícula. Não está claro como a nota de recuperação substitui ou compõe a média. (Provável: regra incompleta no código.)
2. Aprovação por média e por faltas ficam em flags separadas e contraditórias possíveis (`aprovado`, `aprovado_recupera`, `aprovado_conselho`, `reprovado_*`). Não há uma regra única de resultado final.
3. Existe uma média simples, mas os pesos de 50/20/15/15 são fixos no código, sem configuração por rede ou escola.
4. A média ignora trimestres sem nota: um aluno com uma só nota lançada tem média igual a ela, e pode parecer aprovado antes de o ano acabar.
5. Conselho de classe altera a média para 5,0 por uma ação GET (sem autorização por papel visível, sem justificativa, sem trilha).
6. O limite de 25% de faltas usa a carga horária anual **da disciplina**, mas o código marca reprovação por faltas em **todas** as disciplinas da turma do aluno (efeito colateral provável não intencional).
7. Cálculo feito em `save()` com várias consultas e sinais encadeados: sujeito a corrida e a divergência entre tabelas.
8. Parecer descritivo é criado automaticamente por trimestre na matrícula (signal).
9. Há um bloco antigo da mesma lógica comentado no arquivo, com regra diferente (média tratando ausente como 0): evidência de mudança de regra sem registro.

## 3. Decisões necessárias do responsável (Pendente)

1. **Períodos:** trimestres, bimestres ou configurável por rede/ano letivo? Há período final separado?
2. **Fórmula da nota do período:** manter 50/20/15/15 ou pesos configuráveis? A prova paralela substitui a nota quando maior?
3. **Média final:** média simples dos períodos (como hoje)? Período sem nota conta como zero ou é ignorado?
4. **Média mínima de aprovação:** 5,0 em todas as redes?
5. **Recuperação final:** como entra no resultado? (substitui a média se maior; média entre as duas; nota mínima 5 exigida)
6. **Conselho de classe:** continua existindo? Quem decide (papel), com que justificativa, e a nota vira 5,0 ou só o resultado muda?
7. **Faltas:** limite de 25% por disciplina ou do total do ano? A reprovação por faltas é por disciplina ou geral? Há abono/justificativa?
8. **Resultado final do ano:** estados desejados (aprovado, aprovado pelo conselho, recuperação, reprovado por nota, reprovado por faltas, transferido...)?
9. **Educação infantil e anos iniciais:** usam parecer descritivo em vez de nota? Em quais etapas?

## 4. Proposta técnica (para quando as regras forem confirmadas)

- Regras como **configuração versionada por rede e ano letivo** (períodos, pesos, média mínima, regra de recuperação, limite de faltas), não como constantes no código.
- Cálculo em **funções puras** (entrada: notas e configuração; saída: média e resultado) com testes por tabela de casos, sem signals.
- **Resultado final** como um único estado calculado e persistido por matrícula/disciplina, com origem registrada.
- Toda alteração de nota, recuperação e decisão de conselho **auditada com antes/depois**, exigindo papel e justificativa.
- Notas com `Decimal`, escala 0-10, e restrições de banco (nota entre 0 e 10).
