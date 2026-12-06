"""Desempenho: o número de consultas NÃO cresce com o volume (sem N+1) em telas, APIs e serviços.

Cada cenário roda em três tamanhos com dados fictícios do `semear`: base (1 escola, 2 turmas,
6 estudantes), mais estudantes (30) e mais estrutura (3 escolas, 4 turmas). O número de
consultas deve ser IGUAL ao da base. Mede consultas, que são determinísticas; tempo de parede
não é verificado aqui (ver docs/DESEMPENHO.md).
"""

import pytest
from django.db import connection, transaction
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from apps.avaliacao.boletim import relatorio_da_turma
from apps.estrutura_academica.demo import semear
from apps.estrutura_academica.models import TurmaDisciplina
from apps.identidade.models import Usuario
from apps.matriculas.models import Matricula
from apps.responsaveis.models import Responsavel
from tests.helpers import logar, token_para, verificar

pytestmark = pytest.mark.django_db
BASE = dict(escolas=1, turmas=2, estudantes=6)
MAIS_ESTUDANTES = dict(escolas=1, turmas=2, estudantes=30)
MAIS_ESTRUTURA = dict(escolas=3, turmas=4, estudantes=6)


def user(email):
    return Usuario.objects.get(email=email)


def _api(usuario, escopo):
    c = Client()
    c.defaults["HTTP_AUTHORIZATION"] = f"Bearer {token_para(usuario, escopo)}"
    return c


def cenarios(acessos):
    gestor = user(acessos["gestor_escola_1"])
    admin = user(acessos["admin_rede"])
    prof = user(acessos["professor_2_escola_1"])
    grade = TurmaDisciplina.objects.filter(professor=prof).order_by("pk").first()
    turma = grade.turma
    mat = Matricula.objects.filter(turma=turma, situacao="ativa").order_by("pk").first()
    resp = Responsavel.objects.filter(vinculos__estudante=mat.estudante).first() or (
        Responsavel.objects.order_by("pk").first()
    )
    conta = Usuario.objects.create_user(email="responsavel.desempenho@exemplo.invalid")
    resp.conta = conta
    resp.save(update_fields=["conta"])
    vinc = resp.vinculos.first()
    mat_filho = Matricula.objects.filter(estudante=vinc.estudante, situacao="ativa").first()
    gc, ac, pc = logar(Client(), gestor), logar(Client(), admin), logar(Client(), prof)
    papi = _api(prof, "professor")
    rapi = _api(conta, "responsavel")
    escola = turma.escola
    periodo = grade.turma.ano_letivo.periodos.order_by("ordem").first()
    return {
        "painel_gestor": (gc, reverse("portal:painel")),
        "painel_admin_da_rede": (ac, reverse("portal:painel")),
        "painel_professor": (pc, reverse("portal:painel")),
        "indicadores": (gc, reverse("portal:indicadores", args=[escola.pk])),
        "turma": (pc, reverse("portal:turma", args=[turma.pk])),
        "frequencia": (pc, reverse("portal:frequencia", args=[grade.pk])),
        "notas": (pc, reverse("portal:notas", args=[grade.pk])),
        "recuperacao": (pc, reverse("portal:recuperacao", args=[grade.pk])),
        "fechamento": (gc, reverse("portal:fechamento", args=[turma.pk])),
        "boletim": (gc, reverse("portal:boletim", args=[mat.pk])),
        "api_prof_disciplinas": (papi, reverse("v1:prof_disciplinas")),
        "api_prof_estudantes": (papi, reverse("v1:prof_estudantes", args=[grade.pk])),
        "api_prof_notas": (
            papi,
            reverse("v1:prof_notas", args=[grade.pk]) + f"?periodo={periodo.pk}",
        ),
        "api_prof_recuperacao": (papi, reverse("v1:prof_recuperacao", args=[grade.pk])),
        "api_prof_pendencias": (papi, reverse("v1:prof_pendencias")),
        "api_resp_estudantes": (rapi, reverse("v1:resp_estudantes")),
        "api_resp_boletim": (rapi, reverse("v1:resp_boletim", args=[mat_filho.pk])),
        "api_resp_frequencia": (rapi, reverse("v1:resp_frequencia", args=[mat_filho.pk])),
        "servico_relatorio_da_turma": (None, (verificar(gestor), turma.pk)),
    }


NOMES = [
    "painel_gestor", "painel_admin_da_rede", "painel_professor", "indicadores", "turma",
    "frequencia", "notas", "recuperacao", "fechamento", "boletim", "api_prof_disciplinas",
    "api_prof_estudantes", "api_prof_notas", "api_prof_recuperacao", "api_prof_pendencias",
    "api_resp_estudantes", "api_resp_boletim", "api_resp_frequencia",
    "servico_relatorio_da_turma",
]  # fmt: skip


def consultas(nome, tamanho):
    with transaction.atomic():
        acessos = semear(ano=2026, **tamanho)["acessos"]
        cliente, alvo = cenarios(acessos)[nome]
        with CaptureQueriesContext(connection) as q:
            if cliente is None:
                relatorio_da_turma(*alvo)
                status = 200
            else:
                status = cliente.get(alvo).status_code
        transaction.set_rollback(True)
    return status, len(q)


# Cresce com o número de turmas do professor (uma rodada de consultas por turma × período),
# não com estudantes. Conhecido e pendente; `strict` avisa quando for corrigido.
CRESCE_COM_TURMAS = {"api_prof_pendencias"}


@pytest.mark.parametrize("nome", NOMES)
def test_consultas_nao_crescem_com_estudantes(nome):
    s1, n1 = consultas(nome, BASE)
    s2, n2 = consultas(nome, MAIS_ESTUDANTES)
    assert s1 == s2 == 200, (nome, s1, s2)
    assert n1 == n2, f"{nome}: {n1} consultas com 6 estudantes e {n2} com 30 (N+1?)"
    assert n2 <= 70, f"{nome}: {n2} consultas é muito, mesmo constante"


@pytest.mark.parametrize(
    "nome",
    [
        pytest.param(n, marks=pytest.mark.xfail(strict=True, reason="N+1 por turma × período"))
        if n in CRESCE_COM_TURMAS
        else n
        for n in NOMES
    ],
)
def test_consultas_nao_crescem_com_escolas_e_turmas(nome):
    s1, n1 = consultas(nome, BASE)
    s2, n2 = consultas(nome, MAIS_ESTRUTURA)
    assert s1 == s2 == 200, (nome, s1, s2)
    assert n1 == n2, f"{nome}: {n1} consultas na base e {n2} com 3 escolas e 4 turmas (N+1?)"
