"""Tela de lançamento de frequência: acesso, CSRF, erros acessíveis e persistência."""

from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from django.test import Client
from django.urls import reverse

from apps.auditoria.models import RegistroAuditoria
from apps.frequencia.models import Frequencia
from tests.helpers import logar
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db

SEGUNDA = date(2026, 3, 2)


@pytest.fixture
def pf(_av):  # noqa: F811
    return SimpleNamespace(**vars(_av))


def url(pf):
    return reverse("portal:frequencia", args=[pf.g_mat.pk])


def corpo(pf, data=SEGUNDA, joao="presente", maria="falta", numero=1):
    return {
        "data": data.isoformat(),
        "numero": numero,
        f"m_{pf.m_joao.pk}": joao,
        f"m_{pf.m_maria.pk}": maria,
    }


def test_anonimo_e_outros_perfis(client, pf):
    assert client.get(url(pf)).status_code == 302
    logar(client, pf.prof2)
    assert client.get(url(pf)).status_code == 403  # professor sem esta disciplina
    logar(client, pf.u.gestor_b1)
    assert client.get(url(pf)).status_code == 404  # outra rede
    logar(client, pf.gestor_a2)
    assert client.get(url(pf)).status_code == 404  # outra escola
    assert client.get(reverse("portal:frequencia", args=[999999])).status_code == 404


def test_professor_ve_a_tela_com_estudantes(client, pf):
    logar(client, pf.u.prof_a1)
    r = client.get(url(pf), {"data": SEGUNDA.isoformat()})
    html = r.content.decode()
    assert r.status_code == 200 and pf.m_joao.estudante.nome_completo in html
    assert html.count('type="radio"') == 6 and "csrfmiddlewaretoken" in html


def test_salva_e_corrige_a_frequencia(client, pf):
    logar(client, pf.u.prof_a1)
    r = client.post(url(pf), corpo(pf))
    assert r.status_code == 302 and "salvo=1" in r["Location"]
    assert Frequencia.objects.get(matricula=pf.m_maria).situacao == "falta"
    assert "Frequência salva." in client.get(r["Location"]).content.decode()
    html = client.get(url(pf), {"data": SEGUNDA.isoformat()}).content.decode()
    assert 'value="falta" checked' in html  # reabre com o que foi salvo
    client.post(url(pf), corpo(pf, maria="justificada"))
    assert Frequencia.objects.get(matricula=pf.m_maria).situacao == "justificada"
    assert RegistroAuditoria.objects.filter(acao="frequencia.registrada").count() == 2


def test_erros_aparecem_e_nada_e_gravado(client, pf, monkeypatch):
    logar(client, pf.u.prof_a1)
    # Data "de hoje" fixa: antes dependia do dia da semana em que a suíte rodava
    # (hoje+3 caía em fim de semana e acusava "dia letivo" em vez de "futura").
    monkeypatch.setattr(
        "apps.frequencia.services.timezone", SimpleNamespace(localdate=lambda: SEGUNDA)
    )
    futuro = SEGUNDA + timedelta(days=2)  # quarta-feira, dia letivo
    for data, trecho in [(futuro, "futura"), (date(2026, 3, 1), "dia letivo")]:
        r = client.post(url(pf), corpo(pf, data=data))
        assert (
            r.status_code == 200
            and trecho in r.content.decode()
            and 'role="alert"' in r.content.decode()
        )
    r = client.post(url(pf), corpo(pf, joao="talvez"))
    assert r.status_code == 200 and "inválida" in r.content.decode()
    assert not Frequencia.objects.exists()


def test_erro_mantem_as_escolhas_do_usuario(client, pf):
    logar(client, pf.u.prof_a1)
    r = client.post(url(pf), corpo(pf, data=date(2026, 3, 1), joao="falta", maria="justificada"))
    html = r.content.decode()
    assert 'value="falta" checked' in html and 'value="justificada" checked' in html


def test_ids_de_outra_turma_no_corpo_sao_ignorados(client, pf):
    logar(client, pf.u.prof_a1)
    dados = corpo(pf)
    dados["m_999999"] = "falta"
    dados["m_abc"] = "falta"
    assert client.post(url(pf), dados).status_code == 302
    assert Frequencia.objects.count() == 2


def test_post_sem_marcacao_nenhuma_e_recusado(client, pf):
    logar(client, pf.u.prof_a1)
    r = client.post(url(pf), {"data": SEGUNDA.isoformat(), "numero": 1})
    assert r.status_code == 200 and 'role="alert"' in r.content.decode()


def test_csrf_e_obrigatorio_no_post(pf):
    c = Client(enforce_csrf_checks=True)
    logar(c, pf.u.prof_a1)
    assert c.post(url(pf), corpo(pf)).status_code == 403
    assert not Frequencia.objects.exists()


def test_metodo_nao_permitido(client, pf):
    logar(client, pf.u.prof_a1)
    assert client.put(url(pf)).status_code == 405


def test_data_e_numero_invalidos_na_url_nao_quebram(client, pf):
    logar(client, pf.u.prof_a1)
    r = client.get(url(pf), {"data": "lixo", "numero": "x"})
    assert r.status_code == 200
    assert client.post(url(pf), {**corpo(pf), "numero": "x"}).status_code in (200, 302)


def test_turma_lista_so_as_disciplinas_que_a_pessoa_pode_lancar(client, pf):
    pf.g_por.professor = pf.prof2
    pf.g_por.save()
    outra = reverse("portal:frequencia", args=[pf.g_por.pk])
    logar(client, pf.u.prof_a1)
    html = client.get(reverse("portal:turma", args=[pf.t_a1.pk])).content.decode()
    assert url(pf) in html and outra not in html
    logar(client, pf.sec_a1)
    html = client.get(reverse("portal:turma", args=[pf.t_a1.pk])).content.decode()
    assert url(pf) in html and outra in html


def test_estudante_sem_marcacao_e_ignorado_nao_vira_erro(client, pf):
    logar(client, pf.u.prof_a1)
    dados = corpo(pf)
    del dados[f"m_{pf.m_maria.pk}"]
    assert client.post(url(pf), dados).status_code == 302
    assert list(Frequencia.objects.values_list("matricula_id", flat=True)) == [pf.m_joao.pk]
