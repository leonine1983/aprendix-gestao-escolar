"""Indicadores de gestão: valores, base de cálculo, escopo, auditoria e página."""

from datetime import date
from decimal import Decimal

import pytest
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import Client
from django.urls import reverse

from apps.auditoria.models import RegistroAuditoria
from apps.avaliacao.models import ResultadoFinal
from apps.estrutura_academica.models import Disciplina, TurmaDisciplina
from apps.estudantes.models import Estudante
from apps.frequencia.services import registrar_frequencia
from apps.identidade.models import Usuario
from apps.indicadores.catalogo import CATALOGO
from apps.indicadores.services import indicadores_da_escola
from apps.instituicoes.models import Papel, Vinculo
from apps.matriculas.services import matricular
from tests.helpers import logar, verificar
from tests.test_matriculas import NASC
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db
HOJE = date(2026, 11, 24)


@pytest.fixture
def ind(_esc_base):  # noqa: F811
    e = _esc_base
    e.carla = Estudante.objects.create(
        rede=e.rede_a, escola_cadastro=e.a1, nome_completo="Carla Fictícia", data_nascimento=NASC
    )
    e.coord = Usuario.objects.create_user(email="coord.a1@exemplo.invalid")
    Vinculo.objects.create(usuario=e.coord, papel=Papel.COORDENADOR, rede=e.rede_a, escola=e.a1)
    verificar(e.coord)
    e.mat = Disciplina.objects.create(rede=e.rede_a, nome="Matemática")
    e.grade = TurmaDisciplina.objects.create(turma=e.t_a1, disciplina=e.mat, professor=e.u.prof_a1)
    e.m_joao = matricular(e.sec_a1, e.joao.pk, e.t_a1.pk, data_inicio=date(2026, 2, 2))
    e.m_maria = matricular(e.sec_a1, e.maria.pk, e.t_a1.pk, data_inicio=date(2026, 2, 2))
    e.m_carla = matricular(e.sec_a1, e.carla.pk, e.t_a1_outra.pk, data_inicio=date(2026, 2, 2))
    return e


def por_codigo(r):
    return {i["definicao"].codigo: i for i in r["indicadores"]}


def calcular(e, usuario=None, ano=None):
    return indicadores_da_escola(usuario or e.u.gestor_a1, e.a1.pk, ano or e.ano.pk, hoje=HOJE)


def turma_de(item, nome):
    return next(t for t in item["turmas"] if t["turma"] == nome)


def test_matriculas_e_ocupacao(ind):
    r = por_codigo(calcular(ind))
    assert r["matriculas_ativas"]["escola"]["valor"] == 3
    # vagas: 1A=2 e 1B=2 → 3 ativas em 4 vagas
    assert r["taxa_ocupacao"]["escola"] == {"valor": Decimal("75.0"), "base": 4, "sem_dados": False}
    assert turma_de(r["taxa_ocupacao"], "1A")["valor"] == Decimal("100.0")
    assert turma_de(r["taxa_ocupacao"], "1B")["valor"] == Decimal("50.0")


def test_matricula_encerrada_nao_conta_como_ativa(ind):
    from apps.matriculas.services import encerrar_matricula

    encerrar_matricula(ind.sec_a1, ind.m_maria.pk, "transferida", motivo="Mudou de cidade")
    r = por_codigo(calcular(ind))
    assert r["matriculas_ativas"]["escola"]["valor"] == 2
    assert turma_de(r["matriculas_ativas"], "1A")["valor"] == 1


def test_presenca_conta_justificada_como_ausencia_e_ignora_o_futuro(ind):
    j, m = ind.m_joao.pk, ind.m_maria.pk
    registrar_frequencia(ind.u.prof_a1, ind.grade.pk, date(2026, 3, 2), {j: "presente", m: "falta"})
    registrar_frequencia(
        ind.u.prof_a1, ind.grade.pk, date(2026, 3, 3), {j: "justificada", m: "presente"}
    )
    registrar_frequencia(
        ind.u.prof_a1, ind.grade.pk, date(2026, 12, 1), {j: "falta", m: "falta"}
    )  # depois de "hoje": fora
    r = por_codigo(calcular(ind))["taxa_presenca"]
    assert r["escola"] == {"valor": Decimal("50.0"), "base": 4, "sem_dados": False}
    assert turma_de(r, "1B")["sem_dados"] and turma_de(r, "1B")["valor"] is None


def test_sem_base_o_valor_e_sem_dados_nunca_zero(ind):
    r = por_codigo(calcular(ind))
    for codigo in ("taxa_presenca", "taxa_aprovacao", "taxa_reprovacao", "taxa_abandono"):
        assert r[codigo]["escola"] == {"valor": None, "base": 0, "sem_dados": True}
        assert all(t["valor"] is None for t in r[codigo]["turmas"])


def test_resultados_finais_excluem_transferidos_da_base(ind):
    def fechar(m, turma, situacao):
        ResultadoFinal.objects.create(
            matricula=m, turma=turma, situacao=situacao, fechado_por=ind.u.gestor_a1
        )

    fechar(ind.m_joao, ind.t_a1, "aprovado_conselho")
    fechar(ind.m_maria, ind.t_a1, "reprovado")
    fechar(ind.m_carla, ind.t_a1_outra, "transferido")
    r = por_codigo(calcular(ind))
    assert r["taxa_aprovacao"]["escola"] == {
        "valor": Decimal("50.0"),
        "base": 2,
        "sem_dados": False,
    }
    assert r["taxa_reprovacao"]["escola"]["valor"] == Decimal("50.0")
    assert r["taxa_abandono"]["escola"] == {"valor": Decimal("0.0"), "base": 2, "sem_dados": False}
    assert turma_de(r["taxa_aprovacao"], "1B")["sem_dados"]  # só havia transferido


def test_abandono_e_dependencia(ind):
    for m, s in ((ind.m_joao, "aprovado_dependencia"), (ind.m_maria, "evadido")):
        ResultadoFinal.objects.create(
            matricula=m, turma=ind.t_a1, situacao=s, fechado_por=ind.u.gestor_a1
        )
    r = por_codigo(calcular(ind))
    assert r["taxa_aprovacao"]["escola"]["valor"] == Decimal("50.0")
    assert r["taxa_abandono"]["escola"]["valor"] == Decimal("50.0")
    assert r["taxa_reprovacao"]["escola"]["valor"] == Decimal("0.0")


def test_arredondamento_meio_para_cima(ind):
    from apps.indicadores.services import _pct

    assert _pct(1, 8) == Decimal("12.5") and _pct(1, 3) == Decimal("33.3")
    assert _pct(2, 3) == Decimal("66.7") and _pct(1, 16) == Decimal("6.3")
    assert _pct(0, 5) == Decimal("0.0") and _pct(3, 0) is None


def test_ano_padrao_e_o_mais_recente_e_ano_de_outra_rede_da_404(ind):
    padrao = indicadores_da_escola(ind.u.gestor_a1, ind.a1.pk, hoje=HOJE)
    assert padrao["ano"].ano == 2027
    assert por_codigo(padrao)["matriculas_ativas"]["escola"]["valor"] == 0
    for invalido in (ind.ano_b.pk, 999999, "abc"):
        with pytest.raises(Http404):
            indicadores_da_escola(ind.u.gestor_a1, ind.a1.pk, invalido, hoje=HOJE)


@pytest.mark.parametrize("quem", ["gestor_a1", "admin_a"])
def test_gestao_ve(ind, quem):
    assert calcular(ind, getattr(ind.u, quem))["indicadores"]


def test_coordenacao_ve(ind):
    assert calcular(ind, ind.coord)["indicadores"]


@pytest.mark.parametrize("quem", ["sec_a1", "prof_a1"])
def test_secretaria_e_professor_nao_veem(ind, quem):
    usuario = ind.sec_a1 if quem == "sec_a1" else ind.u.prof_a1
    with pytest.raises(PermissionDenied):
        calcular(ind, usuario)
    assert not RegistroAuditoria.objects.filter(acao="indicadores.consultados").exists()


@pytest.mark.parametrize("quem", ["gestor_a2", "gestor_b1", "sem_vinculo"])
def test_fora_do_escopo_e_404(ind, quem):
    usuario = ind.gestor_a2 if quem == "gestor_a2" else verificar(getattr(ind.u, quem))
    with pytest.raises(Http404):
        calcular(ind, usuario)


def test_auditoria_so_com_ids_e_sem_dado_pessoal(ind):
    calcular(ind)
    r = RegistroAuditoria.objects.get(acao="indicadores.consultados")
    assert r.entidade_id == str(ind.a1.pk) and r.contexto == {"ano_letivo_id": ind.ano.pk}
    assert "Fictício" not in str(list(RegistroAuditoria.objects.values()))


def test_resultado_nao_carrega_dado_pessoal_e_cobre_o_catalogo(ind):
    r = calcular(ind)
    assert [i["definicao"].codigo for i in r["indicadores"]] == [c.codigo for c in CATALOGO]
    texto = str(r["indicadores"])
    assert all(n not in texto for n in ("João", "Maria", "Carla", "@"))
    for c in CATALOGO:
        assert all((c.nome, c.definicao, c.formula, c.origem, c.periodo, c.unidade))


def test_numero_de_consultas_nao_cresce_com_turmas(ind, django_assert_max_num_queries):
    with django_assert_max_num_queries(16):
        calcular(ind)


def test_pagina_mostra_definicao_e_nenhum_nome(ind):
    c = logar(Client(), ind.u.gestor_a1)
    r = c.get(reverse("portal:indicadores", args=[ind.a1.pk]) + f"?ano={ind.ano.pk}")
    html = r.content.decode()
    assert r.status_code == 200 and "Como é calculado" in html and "Fórmula" in html
    assert "75,0%" in html and "sem dados" in html
    assert "Fictício" not in html
    painel = c.get(reverse("portal:painel")).content.decode()
    assert reverse("portal:indicadores", args=[ind.a1.pk]) in painel


def test_pagina_exige_login_papel_e_escopo(ind):
    url = reverse("portal:indicadores", args=[ind.a1.pk])
    assert Client().get(url).status_code == 302
    assert logar(Client(), ind.u.prof_a1).get(url).status_code == 403
    assert logar(Client(), ind.sec_a1).get(url).status_code == 403
    assert logar(Client(), ind.gestor_a2).get(url).status_code == 404
    assert logar(Client(), ind.u.gestor_a1).get(url + "?ano=999999").status_code == 404
    painel = logar(Client(), ind.u.prof_a1).get(reverse("portal:painel")).content.decode()
    assert url not in painel


def test_escola_sem_turmas_no_ano_nao_tem_ocupacao(ind):
    r = indicadores_da_escola(ind.gestor_a2, ind.a2.pk, ind.ano_prox.pk, hoje=HOJE)
    ocup = por_codigo(r)["taxa_ocupacao"]
    assert ocup["escola"] == {"valor": None, "base": 0, "sem_dados": True}
    assert ocup["turmas"] == []
