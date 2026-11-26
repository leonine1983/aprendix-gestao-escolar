# Plano técnico: avaliação escolar configurável

Status: **PROPOSTA para aprovação** (25/11/2026). Nenhum código foi alterado. Origem: prompt do responsável do projeto ("Sistema de Avaliação Escolar Configurável") e as respostas dadas em 24–25/11.

## 1. Situação atual (Confirmado por leitura do repositório novo)

O app `avaliacao` já existe e segue a arquitetura: `Nota` (valor único 0–10 por matrícula/disciplina/período), `NotaRecuperacao`, `DecisaoConselho`, regras puras em `avaliacao/regras.py` com média simples, mínimo 5,0, recuperação que substitui se maior, conselho que muda só o resultado, faltas >= 25% por disciplina. `PeriodoLetivo` existe em `estrutura_academica` (ordem, nome, datas). 388 testes. Não há dados de produção (base limpa), logo é possível reestruturar sem migrar dados.

**Não criar módulo paralelo:** a configurável **evolui** `avaliacao` e `estrutura_academica`. As regras fixas atuais viram o **modelo padrão** (default), não código imutável.

## 2. Como as decisões já dadas se encaixam

| Decisão anterior | Passa a ser |
|---|---|
| Média simples, mínimo 5,0, recuperação substitui se maior, conselho só muda resultado, faltas 25% | Valores **padrão** do modelo de avaliação; cada rede/escola pode trocar |
| Nota do período como valor único | Caso particular: modelo com **um** critério de 10 pontos |
| Resultados finais: aprovado/reprovado, aprovado pelo conselho, aprovado com dependência, transferido/evadido | Enumeração de situações finais; "com dependência" só quando o modelo permitir e com limite configurável |
| Parecer descritivo em etapas definidas | Modalidade `PARECER` por etapa (Educação Infantil obrigatória; anos iniciais configurável) |

## 3. Modelo de dados proposto

**Configuração (versionada e imutável depois de usada):**
- `ModeloAvaliacao`: rede, escola (opcional), ano letivo, nome, **versão**, modalidade (`NOTA_NUMERICA`, `CONCEITO`, `PARECER`, `HABILIDADES`), abrangência opcional por etapa/série e por disciplina, `padrao_da_rede`, `personalizavel_pela_escola`. Herança de escopo: disciplina > etapa/série > escola > rede.
- `CriterioAvaliacao`: modelo, nome, `pontuacao_maxima`, `peso` (percentual ou pontos diretos), ordem, regra de consolidação (soma, média, melhores N). Validação: soma = pontuação total do modelo.
- `RegraResultado`: modelo; fórmula da média anual **escolhida entre fórmulas implementadas e testadas** (média simples, ponderada por período, soma de períodos, maior nota) com parâmetros; média mínima; recuperação por período e final com modo (substitui se maior, média entre as duas, nota mínima); limite de faltas; conselho permitido (e papel); dependência permitida (máx. de disciplinas). **Sem expressões livres/`eval`** (segurança); fórmula nova = código novo testado.
- `PeriodoLetivo` ampliado: prazo de lançamento, início/fim de recuperação, data de fechamento; modelos prontos (bimestral, trimestral, semestral) e "outro" autorizado.
- **Regra de imutabilidade:** quando existe nota lançada com base num modelo, ele não pode ser editado; muda-se criando nova versão para o próximo período/ano. Nada de alteração silenciosa. Anos anteriores nunca são afetados.

**Lançamento:**
- `Avaliacao` (atividade dentro de um critério: descrição, pontuação máxima, individual ou coletiva, período, disciplina da turma) e `NotaAvaliacao` (valor <= máximo da avaliação). A nota do período é **calculada** pelo serviço a partir das avaliações; as validações valem no servidor.
- O `Nota` atual vira o resultado consolidado do período (persistido no fechamento do período para o boletim).

**Fechamento e resultado:**
- `FechamentoPeriodo` e `FechamentoAno`: estado (aberto, em conferência, fechado), responsável, data. Reabertura exige gestor/admin, justificativa e auditoria.
- `ResultadoFinal` (matrícula e disciplina): situação, média, **explicação estruturada** ("como foi calculado"), versão do modelo usada.

**Educação infantil e pareceres:** `RegistroDesenvolvimento` (matrícula, período, campo de experiências da BNCC, texto, autor), `Parecer` descritivo; sem nota numérica, sem retenção.

**Papéis:** novo papel `COORDENADOR` (supervisiona e consulta avaliações, não lança nota). Matriz de permissões por operação documentada e testada; configurar a rede = admin da rede; a escola = gestor, se a rede permitir.

## 4. Etapas de entrega (cada uma com PR, testes e mutações próprios)

| Etapa | Conteúdo | Depende de |
|---|---|---|
| A | Períodos configuráveis (modelos bimestral/trimestral/semestral/outro, prazos, fechamento) | — |
| B | `ModeloAvaliacao`, critérios, herança de escopo, versionamento e imutabilidade | A |
| C | Lançamento por critério/avaliação e cálculo do período no servidor | B |
| D | `RegraResultado` configurável, recuperação, conselho, dependência, explicação do cálculo | C |
| E | Fechamento de período e de ano, resultados finais persistidos, reabertura auditada, histórico de notas | D |
| F | Educação infantil e anos iniciais (parecer, desenvolvimento, conceitos, habilidades) | B |
| G | Dados do boletim (estrutura + explicação) e relatórios gerenciais com escopo | E |
| H | Telas (Fase 6): configuração, lançamento do professor, boletim, **tutorial interativo** | A–G |

Cada etapa só avança com testes verdes, mutações manuais e documentação. Tudo no servidor; auditoria antes/depois; transações e `select_for_update` onde houver corrida.

## 5. O que este plano NÃO entrega sozinho (honestidade)

- **Tutorial interativo com imagens reais, animações e simulador, e boletim em PDF** dependem das telas (etapa H / Fase 6). Antes disso só é possível entregar o **conteúdo** do guia (texto e exemplos, p. ex. 4+3+2+1=10) e o **simulador de cálculo como serviço**, não a experiência visual.
- Conformidade com a legislação e normas de cada sistema de ensino **não** pode ser garantida só por código: as fórmulas e regras são configuráveis e documentadas, mas a validação normativa é do responsável pedagógico da rede.
- Vídeos curtos não são gerados por esta sessão.

## 6. Riscos e decisões a confirmar

1. **Escopo grande:** é o maior bloco do produto (estimativa: 7 etapas de backend antes das telas). Recomendado começar por A e B e reavaliar.
2. **Fórmulas permitidas:** começar com as 4 listadas; outras só mediante pedido (cada uma exige teste).
3. **Papel COORDENADOR:** criar como proposto? (afeta `Papel` e permissões existentes)
4. **Dependência:** número máximo de disciplinas e regra de aprovação com dependência por rede (sem padrão nacional único).
5. **Conceitos e habilidades:** escalas definidas por rede (ex.: A/B/C ou "desenvolvido/em desenvolvimento").
6. **Compatibilidade:** as 388 regras de teste atuais continuam valendo como modelo padrão; testes serão adaptados, não removidos.
