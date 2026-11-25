"""Regras puras de avaliação (sem banco): tabela de casos."""

from decimal import Decimal as D

import pytest

from apps.avaliacao import regras
from apps.avaliacao.regras import Resultado as R

N = None


@pytest.mark.parametrize(
    ("notas", "esperado"),
    [
        ([], N),
        ([N, N], N),
        ([D("7")], D("7.00")),
        ([D("6"), D("8")], D("7.00")),
        ([D("5"), N, D("6")], D("5.50")),  # período sem nota é ignorado
        ([D("0"), D("10")], D("5.00")),
        ([D("4.99"), D("5.00"), D("5.00")], D("5.00")),  # 4.996... arredonda para 5.00
        ([D("3.333"), D("3.333"), D("3.334")], D("3.33")),
    ],
)
def test_media_periodos(notas, esperado):
    assert regras.media_periodos(notas) == esperado


@pytest.mark.parametrize(
    ("media", "rec", "esperado"),
    [
        (D("4"), N, D("4")),
        (D("4"), D("6"), D("6.00")),  # substitui se maior
        (D("4"), D("3"), D("4")),  # recuperação menor não piora
        (D("6.5"), D("5"), D("6.5")),
        (N, D("7"), D("7.00")),
        (N, N, N),
    ],
)
def test_media_apos_recuperacao(media, rec, esperado):
    assert regras.media_apos_recuperacao(media, rec) == esperado


@pytest.mark.parametrize(
    ("faltas", "carga", "esperado"),
    [
        (0, 80, False),
        (19, 80, False),
        (20, 80, True),  # exatamente 25% reprova (>=)
        (21, 80, True),
        (50, N, False),  # sem carga horária não aplica
        (50, 0, False),
        (1, 3, True),
    ],
)
def test_limite_de_faltas(faltas, carga, esperado):
    assert regras.passou_limite_de_faltas(faltas, carga) is esperado


CASOS = [
    # notas, rec, conselho, faltas, carga, média esperada, resultado
    ([], N, False, 0, 80, N, R.SEM_NOTAS),
    ([D("7"), D("8")], N, False, 0, 80, D("7.50"), R.APROVADO),
    ([D("5"), D("5")], N, False, 0, 80, D("5.00"), R.APROVADO),  # limite exato
    ([D("4.99")], N, False, 0, 80, D("4.99"), R.ABAIXO_DA_MEDIA),
    ([D("4")], D("6"), False, 0, 80, D("6.00"), R.APROVADO_RECUPERACAO),
    ([D("4")], D("4"), False, 0, 80, D("4.00"), R.REPROVADO_RECUPERACAO),
    ([D("4")], D("2"), False, 0, 80, D("4.00"), R.REPROVADO_RECUPERACAO),
    ([D("4")], N, True, 0, 80, D("4.00"), R.APROVADO_CONSELHO),  # média NÃO muda
    ([D("4")], D("3"), True, 0, 80, D("4.00"), R.APROVADO_CONSELHO),
    ([D("9")], N, True, 0, 80, D("9.00"), R.APROVADO),  # conselho desnecessário
    ([D("9")], N, False, 20, 80, D("9.00"), R.REPROVADO_FALTAS),  # faltas prevalecem
    ([D("4")], D("9"), True, 25, 80, D("9.00"), R.REPROVADO_FALTAS),
    ([D("9")], N, False, 20, N, D("9.00"), R.APROVADO),  # sem carga: faltas não valem
    ([N, N], D("6"), False, 0, 80, D("6.00"), R.APROVADO_RECUPERACAO),
    ([], N, False, 30, 80, N, R.REPROVADO_FALTAS),
]


@pytest.mark.parametrize(("notas", "rec", "conselho", "faltas", "carga", "media", "res"), CASOS)
def test_resultado_disciplina(notas, rec, conselho, faltas, carga, media, res):
    assert regras.resultado_disciplina(notas, rec, conselho, faltas, carga) == (media, res)


def test_media_minima_e_parametro():
    assert regras.resultado_disciplina([D("6")], media_minima=D("7")) == (
        D("6.00"),
        R.ABAIXO_DA_MEDIA,
    )
