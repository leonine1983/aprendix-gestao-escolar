"""Conteúdo do "GUIA DE CONFIGURAÇÃO DA AVALIAÇÃO ESCOLAR": 7 lições em texto simples.

Só dados (sem HTML): o template escapa tudo. Os exemplos são fictícios e descrevem apenas o que
o sistema faz hoje; o que ainda não existe aparece como "ainda não disponível".
"""

TITULO = "Guia de configuração da avaliação escolar"

LICOES = [
    {
        "titulo": "Visão geral e ordem de configuração",
        "resumo": "Por onde começar e o que depende de quê.",
        "paragrafos": [
            "A avaliação do Aprendix é configurada pela rede. Nada é fixo: a rede decide os "
            "períodos, as escalas, os modelos de avaliação e a regra que define aprovação.",
            "A ordem recomendada é: 1) chaves da rede, 2) períodos do ano letivo, 3) escalas, "
            "4) modelos e critérios, 5) regra de resultado, 6) publicar, 7) simular e conferir.",
            "Só o administrador da rede configura. Professores e gestores usam o que foi "
            "publicado.",
        ],
        "dica": "Configure antes de qualquer lançamento: depois que há notas, parte da "
        "configuração fica travada para proteger o histórico.",
        "tela": ("configuracao_avaliacao", "rede"),
    },
    {
        "titulo": "Períodos letivos",
        "resumo": "Bimestres, trimestres ou semestres.",
        "paragrafos": [
            "Cada ano letivo tem de 1 a 12 períodos. Os modelos prontos são bimestral, "
            "trimestral e semestral.",
            "Cada período pode ter prazo de lançamento, janela de recuperação e fechamento "
            "previsto. Depois do prazo, só a gestão consegue lançar.",
            "Se já existem notas no ano, não é possível trocar o modelo de períodos; só as "
            "datas operacionais podem ser ajustadas.",
        ],
        "dica": "Períodos personalizados ainda não têm tela própria (ainda não disponível).",
        "tela": ("configuracao_avaliacao", "rede"),
    },
    {
        "titulo": "Escalas de conceito e habilidade",
        "resumo": "Níveis como A, B, C usados em conceitos e habilidades.",
        "paragrafos": [
            "Uma escala é uma lista de níveis, cada um com uma sigla e uma descrição. Exemplo: "
            "A - Plenamente desenvolvido; B - Em desenvolvimento; C - Precisa de apoio.",
            "A escala pertence à rede. Enquanto nenhum modelo que a usa estiver publicado, os "
            "níveis podem ser trocados; depois disso ela fica travada.",
        ],
        "dica": "Escolha siglas curtas: elas aparecem nas listas de lançamento.",
        "tela": ("escalas", "rede"),
    },
    {
        "titulo": "Modelos de avaliação e critérios",
        "resumo": "Como a nota de cada período é composta.",
        "paragrafos": [
            "O modelo diz como se avalia: nota numérica, conceito, habilidades ou parecer. "
            "Cada modelo vale para um ano letivo e pode ser da rede toda, de uma etapa ou de "
            "uma disciplina (a mais específica vence).",
            "No modelo de nota numérica, a nota é dividida em critérios. Exemplo: Prova - 4, "
            "Trabalho - 3, Participação - 2, Caderno - 1. A soma deve ser igual à pontuação "
            "total (10) para poder publicar.",
            "O professor cria as avaliações dentro de cada critério e lança as notas em "
            "pontos. O sistema calcula a nota do período: pontos somados divididos pelo total, "
            "vezes 10, com arredondamento para duas casas.",
        ],
        "dica": "Quando há critérios, a nota direta do período fica bloqueada: a nota vem "
        "sempre das avaliações.",
        "tela": ("modelos", "ano"),
    },
    {
        "titulo": "Regra de resultado",
        "resumo": "Média, recuperação, faltas, conselho e dependência.",
        "paragrafos": [
            "A regra define a fórmula da média (simples, ponderada ou maior nota), a média "
            "mínima, o modo de recuperação, o percentual de faltas que reprova, e se o "
            "conselho e a dependência são permitidos.",
            "O padrão do sistema é: média simples dos períodos que têm nota, mínimo 5,0, "
            "recuperação substitui a média se for maior, reprovação por faltas a partir de "
            "25% da carga horária da disciplina.",
            "O conselho só muda o resultado (nunca a média) e exige justificativa.",
        ],
        "dica": "A regra só pode ser editada enquanto o modelo é rascunho.",
        "tela": ("modelos", "ano"),
    },
    {
        "titulo": "Publicar e criar novas versões",
        "resumo": "Por que um modelo publicado não muda.",
        "paragrafos": [
            "Ao publicar, o modelo, seus critérios e sua regra ficam imutáveis. Isso garante "
            "que uma nota lançada hoje seja sempre explicada pela mesma regra.",
            "Para mudar, crie uma nova versão (um novo rascunho copiado do anterior), ajuste e "
            "publique. Um mesmo período não mistura versões.",
        ],
        "dica": "Revise com calma antes de publicar; não há como desfazer, só criar outra versão.",
        "tela": ("modelos", "ano"),
    },
    {
        "titulo": "Simular e conferir",
        "resumo": "Teste a regra antes de usar no ano.",
        "paragrafos": [
            "O simulador recebe notas fictícias, recuperação, faltas e carga horária, e mostra "
            "o resultado com o passo a passo. Nada é gravado.",
            "Experimente os casos de borda: média exatamente na mínima, recuperação maior que "
            "a média, faltas no limite. Confira se o resultado é o que a rede espera.",
            "Depois, peça a um professor que lance em uma turma de teste e confira o boletim.",
        ],
        "dica": "O simulador ainda não simula a decisão do conselho (ainda não disponível).",
        "tela": ("modelos", "ano"),
    },
]
