"""Catálogo de indicadores de gestão: cada um com definição, fórmula, origem e período.

Regra do produto: nenhum número aparece sem dizer o que é, como se calcula, de onde vem e que
período cobre. Sem base de cálculo (denominador zero) o valor é "sem dados", nunca zero nem
estimativa.
"""

from dataclasses import dataclass

PERIODO_ANO = "Ano letivo selecionado, com dados registrados até a data da consulta."
PERIODO_FECHADO = (
    "Ano letivo selecionado, só turmas com o ano fechado (o resultado final só existe "
    "depois do fechamento)."
)


@dataclass(frozen=True)
class Indicador:
    codigo: str
    nome: str
    unidade: str  # "estudantes" ou "%"
    definicao: str
    formula: str
    origem: str
    periodo: str


CATALOGO = (
    Indicador(
        "matriculas_ativas",
        "Matrículas ativas",
        "estudantes",
        "Estudantes com matrícula em situação ativa nas turmas do ano.",
        "contagem de matrículas com situação = ativa",
        "Matrículas (situação atual de cada matrícula).",
        "Ano letivo selecionado, situação na data da consulta.",
    ),
    Indicador(
        "taxa_ocupacao",
        "Ocupação das vagas",
        "%",
        "Parte das vagas das turmas que está preenchida por matrículas ativas.",
        "matrículas ativas ÷ soma das vagas das turmas × 100",
        "Matrículas e vagas cadastradas em cada turma.",
        "Ano letivo selecionado, situação na data da consulta.",
    ),
    Indicador(
        "taxa_presenca",
        "Presença nas aulas",
        "%",
        "Parte dos registros de frequência que são presença. Falta justificada não conta "
        "como presença.",
        "registros presente ÷ (presente + falta + falta justificada) × 100",
        "Registros de frequência aula a aula lançados pelos professores.",
        PERIODO_ANO,
    ),
    Indicador(
        "taxa_aprovacao",
        "Aprovação",
        "%",
        "Parte dos estudantes aprovados (direto, pelo conselho ou com dependência) entre os "
        "que concluíram o ano na escola. Transferidos ficam fora da base.",
        "(aprovado + aprovado pelo conselho + aprovado com dependência) ÷ "
        "(todos os resultados − transferidos) × 100",
        "Resultado final gravado no fechamento do ano de cada turma.",
        PERIODO_FECHADO,
    ),
    Indicador(
        "taxa_reprovacao",
        "Reprovação",
        "%",
        "Parte dos estudantes reprovados entre os que concluíram o ano na escola. "
        "Transferidos ficam fora da base.",
        "reprovado ÷ (todos os resultados − transferidos) × 100",
        "Resultado final gravado no fechamento do ano de cada turma.",
        PERIODO_FECHADO,
    ),
    Indicador(
        "taxa_abandono",
        "Abandono",
        "%",
        "Parte dos estudantes marcados como evadidos no fechamento do ano. Transferidos "
        "ficam fora da base.",
        "evadido ÷ (todos os resultados − transferidos) × 100",
        "Resultado final gravado no fechamento do ano de cada turma.",
        PERIODO_FECHADO,
    ),
)

POR_CODIGO = {i.codigo: i for i in CATALOGO}

# Não calculados ainda (precisam de dado ou decisão que o sistema não tem): ver ROADMAP.
NAO_CALCULADOS = {
    "Distorção idade-série": "Falta definir a idade esperada de cada etapa na rede.",
    "Evolução de aprendizagem": "Falta definir a métrica de comparação entre períodos.",
}
