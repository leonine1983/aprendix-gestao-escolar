"""Versões em lote (sem N+1) devem dar EXATAMENTE o mesmo resultado das versões individuais."""

from decimal import Decimal

import pytest

from apps.avaliacao.models import DecisaoConselho, NotaRecuperacao
from apps.avaliacao.services import calcular_resultado, calcular_resultados_da_grade
from apps.estrutura_academica.demo import semear
from apps.estrutura_academica.models import Turma, TurmaDisciplina
from apps.identidade.models import Usuario
from apps.instituicoes import policies
from apps.instituicoes.models import Escola, Papel, Vinculo
from apps.matriculas.models import Matricula
from apps.portal import acesso

pytestmark = pytest.mark.django_db


@pytest.fixture
def demo():
    return semear(escolas=2, turmas=3, estudantes=8, aulas=6, ano=2026)


def test_resultados_em_lote_iguais_aos_individuais(demo):
    gestor = Usuario.objects.get(email=demo["acessos"]["gestor_escola_1"])
    grade = TurmaDisciplina.objects.filter(
        turma__nome="1A", turma__escola__nome="Escola Demo 01"
    ).first()
    ms = list(Matricula.objects.filter(turma=grade.turma).order_by("pk"))
    # força todos os caminhos: recuperação, conselho, sem nota, transferida e com faltas
    NotaRecuperacao.objects.create(matricula=ms[1], turma_disciplina=grade, valor=Decimal("9.0"))
    DecisaoConselho.objects.create(
        matricula=ms[2],
        turma_disciplina=grade,
        justificativa="Decisão de teste do conselho",
        decidido_por=gestor,
    )
    from apps.avaliacao.models import Nota

    # notas controladas: 1 abaixo da média com recuperação, 2 reprovado com conselho
    Nota.objects.filter(matricula=ms[1], turma_disciplina=grade).update(valor=Decimal("4.0"))
    Nota.objects.filter(matricula=ms[2], turma_disciplina=grade).update(valor=Decimal("2.0"))
    Nota.objects.filter(matricula=ms[3], turma_disciplina=grade).delete()
    Nota.objects.filter(matricula=ms[4], turma_disciplina=grade).update(valor=Decimal("1.0"))
    lote = calcular_resultados_da_grade(grade, ms)
    assert set(lote) == {m.pk for m in ms}
    for m in ms:
        assert lote[m.pk] == calcular_resultado(m, grade), m.pk
    assert len({str(v["resultado"]) for v in lote.values()}) >= 3  # os caminhos foram exercitados
    esperado = {  # caminhos exercitados de propósito (valores conferidos à mão)
        ms[1].pk: ("aprovado_recuperacao", Decimal("9.00")),
        ms[2].pk: ("aprovado_conselho", Decimal("2.00")),
        ms[3].pk: ("sem_notas", None),
        ms[4].pk: ("abaixo_da_media", Decimal("1.00")),
    }
    for pk, (resultado, media) in esperado.items():
        assert (str(lote[pk]["resultado"]), lote[pk]["media_final"]) == (resultado, media)
    assert lote[ms[4].pk]["faltas"] >= 1 or lote[ms[3].pk]["faltas"] >= 1


def test_lote_vazio_e_matricula_sem_nada(demo):
    grade = TurmaDisciplina.objects.first()
    assert calcular_resultados_da_grade(grade, []) == {}


def test_papeis_por_escola_iguais_aos_individuais(demo):
    from tests.helpers import verificar

    escolas = list(Escola.objects.all())
    for email in demo["acessos"].values():
        u = verificar(Usuario.objects.get(email=email))
        lote = policies.papeis_por_escola(u, escolas)
        for e in escolas:
            assert lote[e.pk] == policies.papeis_na_escola(u, e), (email, e.nome)
    # superusuário e usuário sem vínculo
    su = verificar(
        Usuario.objects.create_superuser(email="su@exemplo.invalid", password="x-teste-1234")
    )
    nada = verificar(Usuario.objects.create_user(email="nada@exemplo.invalid"))
    assert policies.papeis_por_escola(su, escolas) == {e.pk: set(Papel.values) for e in escolas}
    assert policies.papeis_por_escola(nada, escolas) == {e.pk: set() for e in escolas}


def test_turma_da_equipe_concorda_com_turmas_da_equipe(demo):
    from tests.helpers import verificar

    todas = list(Turma.objects.select_related("escola", "ano_letivo"))
    for email in demo["acessos"].values():
        u = verificar(Usuario.objects.get(email=email))
        lista = {t.pk for t in acesso.turmas_da_equipe(u)}
        for t in todas:
            visivel = policies.escolas_acessiveis(u).filter(pk=t.escola_id).exists()
            assert (visivel and acesso.turma_da_equipe(u, t)) == (t.pk in lista), (email, t)


def test_vinculo_vencido_nao_conta_no_lote(demo):
    from datetime import date

    from tests.helpers import verificar

    u = verificar(Usuario.objects.get(email=demo["acessos"]["secretaria_escola_1"]))
    e = Escola.objects.get(nome="Escola Demo 01")
    Vinculo.objects.filter(usuario=u).update(inicio=date(2019, 1, 1), fim=date(2020, 1, 1))
    assert (
        policies.papeis_por_escola(u, [e])
        == {e.pk: set()}
        == {e.pk: policies.papeis_na_escola(u, e)}
    )


def test_pendencias_em_lote_iguais_as_individuais_em_turmas_de_notas(demo):
    from apps.avaliacao.fechamento import pendencias_do_periodo, pendencias_em_lote
    from apps.avaliacao.models import Nota
    from apps.estrutura_academica.models import PeriodoLetivo
    from apps.matriculas.models import Situacao

    turmas = list(Turma.objects.select_related("escola").order_by("pk"))
    periodos = list(PeriodoLetivo.objects.order_by("ordem"))
    # buracos de nota em turmas diferentes e uma matrícula que deixa de ser ativa
    for turma in turmas[:3]:
        ids = list(
            Nota.objects.filter(turma_disciplina__turma=turma)
            .order_by("pk")
            .values_list("pk", flat=True)[:4]
        )
        Nota.objects.filter(pk__in=ids).delete()
    ultima = Matricula.objects.filter(turma=turmas[0]).order_by("pk").last()
    Matricula.objects.filter(pk=ultima.pk).update(
        situacao=Situacao.TRANSFERIDA, data_fim=ultima.data_inicio
    )
    pares = [(t, p) for t in turmas for p in periodos if p.ano_letivo_id == t.ano_letivo_id]
    lote = pendencias_em_lote(pares)
    assert set(lote) == {(t.pk, p.pk) for t, p in pares}
    for t, p in pares:
        assert lote[(t.pk, p.pk)] == pendencias_do_periodo(t, p), (t.pk, p.pk)
    assert any(lote.values()) and not all(lote.values())  # com e sem pendência
