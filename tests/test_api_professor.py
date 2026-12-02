"""API do professor: escopo, IDOR/BOLA, frequência (mesmas regras do portal)."""

import json
from datetime import date

import pytest
from django.test import Client
from django.urls import reverse

from apps.auditoria.models import RegistroAuditoria
from apps.frequencia.models import Frequencia
from tests.helpers import logar, token_para
from tests.test_frequencia import (
    _esc_base,  # noqa: F401
    fq,  # noqa: F401
)

pytestmark = pytest.mark.django_db
SEGUNDA = date(2026, 3, 2)


def url(nome, *args):
    return reverse(f"v1:{nome}", args=args)


def api(usuario, escopo="professor"):
    c = Client()
    c.defaults["HTTP_AUTHORIZATION"] = f"Bearer {token_para(usuario, escopo)}"
    return c


def put(c, caminho, corpo):
    return c.put(caminho, json.dumps(corpo), content_type="application/json")


def corpo_freq(fq, **extra):  # noqa: F811
    base = {
        "data": SEGUNDA.isoformat(),
        "numero": 1,
        "marcacoes": [
            {"matricula": fq.m_joao.pk, "situacao": "presente"},
            {"matricula": fq.m_maria.pk, "situacao": "falta"},
        ],
    }
    base.update(extra)
    return base


# --- disciplinas -----------------------------------------------------------------------------


def test_minhas_disciplinas_so_as_atribuidas_a_mim(fq):  # noqa: F811
    r = api(fq.u.prof_a1).get(url("prof_disciplinas"))
    assert r.status_code == 200
    corpo = r.json()
    assert corpo["total"] == 1
    item = corpo["resultados"][0]
    assert item["id"] == fq.g_mat.pk and item["disciplina"] == "Matemática"
    assert set(item) == {"id", "disciplina", "turma", "escola", "ano_letivo"}
    assert api(fq.prof2).get(url("prof_disciplinas")).json()["total"] == 0


def test_secretaria_nao_ve_disciplinas_que_nao_leciona(fq):  # noqa: F811
    assert api(fq.sec_a1).get(url("prof_disciplinas")).json()["total"] == 0


def test_vinculo_vencido_do_professor_some_da_lista(fq):  # noqa: F811
    from apps.instituicoes.models import Vinculo

    Vinculo.objects.filter(usuario=fq.u.prof_a1).update(
        inicio=date(2025, 1, 1), fim=date(2025, 12, 1)
    )
    assert api(fq.u.prof_a1).get(url("prof_disciplinas")).json()["total"] == 0


# --- estudantes ------------------------------------------------------------------------------


def test_estudantes_da_disciplina_sao_so_os_da_turma_ativos(fq):  # noqa: F811
    r = api(fq.u.prof_a1).get(url("prof_estudantes", fq.g_mat.pk))
    assert r.status_code == 200
    nomes = [e["nome"] for e in r.json()["resultados"]]
    assert sorted(nomes) == sorted([fq.joao.nome_completo, fq.maria.nome_completo])
    assert set(r.json()["resultados"][0]) == {"matricula", "nome"}


# --- IDOR / BOLA ------------------------------------------------------------------------------


@pytest.mark.parametrize("nome", ["prof_estudantes", "prof_frequencia"])
def test_professor_de_outra_disciplina_recebe_403(fq, nome):  # noqa: F811
    assert api(fq.prof2).get(url(nome, fq.g_mat.pk) + "?data=2026-03-02").status_code == 403


@pytest.mark.parametrize("nome", ["prof_estudantes", "prof_frequencia"])
def test_outra_escola_recebe_404(fq, nome):  # noqa: F811
    from apps.estrutura_academica.models import Disciplina, TurmaDisciplina

    disc_b = Disciplina.objects.create(rede=fq.rede_b, nome="Matemática B")
    g_b = TurmaDisciplina.objects.create(turma=fq.t_b1, disciplina=disc_b, professor=None)
    r = api(fq.u.prof_a1).get(url(nome, g_b.pk) + "?data=2026-03-02")
    assert r.status_code == 404 and r.json()["codigo"] == "nao_encontrado"
    r = put(api(fq.u.prof_a1), url("prof_frequencia", g_b.pk), corpo_freq(fq))
    assert r.status_code == 404
    assert not Frequencia.objects.exists()


def test_grade_inexistente_e_404(fq):  # noqa: F811
    assert api(fq.u.prof_a1).get(url("prof_estudantes", 999999)).status_code == 404


def test_matricula_de_outra_turma_recusa_tudo(fq):  # noqa: F811
    # Matrícula real, mas de OUTRA turma da mesma escola: o lote inteiro é recusado.
    from apps.estudantes.models import Estudante
    from apps.matriculas.services import matricular

    novo = Estudante.objects.create(
        rede=fq.rede_a,
        escola_cadastro=fq.a1,
        nome_completo="Outra Turma",
        data_nascimento=date(2015, 5, 5),
    )
    outra = matricular(fq.sec_a1, novo.pk, fq.t_a1_outra.pk, data_inicio=SEGUNDA)
    corpo = corpo_freq(fq)
    corpo["marcacoes"].append({"matricula": outra.pk, "situacao": "presente"})
    r = put(api(fq.u.prof_a1), url("prof_frequencia", fq.g_mat.pk), corpo)
    assert r.status_code == 400 and r.json()["codigo"] == "validacao"
    assert not Frequencia.objects.exists()  # tudo ou nada


# --- escopo do token ----------------------------------------------------------------------------


@pytest.mark.parametrize("nome", ["prof_disciplinas", "prof_estudantes", "prof_frequencia"])
def test_token_de_outro_escopo_nao_serve(fq, nome):  # noqa: F811
    args = () if nome == "prof_disciplinas" else (fq.g_mat.pk,)
    for escopo in ("perfil", "responsavel"):
        r = api(fq.u.prof_a1, escopo).get(url(nome, *args) + "?data=2026-03-02")
        assert r.status_code == 403 and r.json()["codigo"] == "escopo_insuficiente"


def test_sem_credencial_401(fq):  # noqa: F811
    assert Client().get(url("prof_disciplinas")).status_code == 401
    assert Client().put(url("prof_frequencia", fq.g_mat.pk)).status_code == 401


# --- frequência ---------------------------------------------------------------------------------


def test_lancar_e_ler_frequencia_com_auditoria(fq):  # noqa: F811
    c = api(fq.u.prof_a1)
    r = put(c, url("prof_frequencia", fq.g_mat.pk), corpo_freq(fq))
    assert r.status_code == 200 and r.json()["marcacoes"][1]["situacao"] == "falta"
    lido = c.get(url("prof_frequencia", fq.g_mat.pk) + "?data=2026-03-02").json()
    assert {(m["matricula"], m["situacao"]) for m in lido["marcacoes"]} == {
        (fq.m_joao.pk, "presente"),
        (fq.m_maria.pk, "falta"),
    }
    reg = RegistroAuditoria.objects.get(acao="frequencia.registrada")
    assert reg.usuario_id == fq.u.prof_a1.pk
    assert "Maria" not in json.dumps(reg.depois) + json.dumps(reg.contexto)


def test_corrigir_frequencia_atualiza(fq):  # noqa: F811
    c = api(fq.u.prof_a1)
    put(c, url("prof_frequencia", fq.g_mat.pk), corpo_freq(fq))
    corpo = corpo_freq(fq, marcacoes=[{"matricula": fq.m_maria.pk, "situacao": "justificada"}])
    assert put(c, url("prof_frequencia", fq.g_mat.pk), corpo).status_code == 200
    assert Frequencia.objects.get(matricula=fq.m_maria).situacao == "justificada"
    assert Frequencia.objects.count() == 2


@pytest.mark.parametrize(
    "mudanca",
    [
        {"data": "2026-03-07"},  # sábado
        {"data": "2099-03-02"},  # futura/fora do ano
        {"data": "02/03/2026"},  # formato
        {"data": None},
        {"numero": 0},
        {"numero": 21},
        {"numero": "x"},
        {"marcacoes": []},
        {"marcacoes": "x"},
        {"marcacoes": [{"matricula": "a", "situacao": "presente"}]},
        {"marcacoes": [{"matricula": 1, "situacao": "talvez"}]},
        {"marcacoes": [{"matricula": 1}]},
    ],
)
def test_entradas_invalidas_dao_400_e_nao_gravam(fq, mudanca):  # noqa: F811
    r = put(api(fq.u.prof_a1), url("prof_frequencia", fq.g_mat.pk), corpo_freq(fq, **mudanca))
    assert r.status_code == 400 and r.json()["codigo"] == "validacao"
    assert not Frequencia.objects.exists()


def test_matricula_repetida_e_recusada(fq):  # noqa: F811
    m = {"matricula": fq.m_joao.pk, "situacao": "presente"}
    r = put(
        api(fq.u.prof_a1), url("prof_frequencia", fq.g_mat.pk), corpo_freq(fq, marcacoes=[m, m])
    )
    assert r.status_code == 400 and not Frequencia.objects.exists()


def test_corpo_que_nao_e_json_da_erro_padrao(fq):  # noqa: F811
    r = api(fq.u.prof_a1).put(
        url("prof_frequencia", fq.g_mat.pk), "isto não é json", content_type="application/json"
    )
    assert r.status_code == 400 and r.json()["codigo"] == "requisicao_malformada"
    r = api(fq.u.prof_a1).put(
        url("prof_frequencia", fq.g_mat.pk), "a=1", content_type="application/x-www-form-urlencoded"
    )
    assert r.status_code == 415


def test_metodos_nao_permitidos(fq):  # noqa: F811
    c = api(fq.u.prof_a1)
    assert (
        c.post(
            url("prof_frequencia", fq.g_mat.pk), "{}", content_type="application/json"
        ).status_code
        == 405
    )
    assert c.delete(url("prof_frequencia", fq.g_mat.pk)).status_code == 405
    assert c.post(url("prof_disciplinas"), "{}", content_type="application/json").status_code == 405


def test_leitura_exige_data_valida(fq):  # noqa: F811
    c = api(fq.u.prof_a1)
    assert c.get(url("prof_frequencia", fq.g_mat.pk)).status_code == 400
    assert c.get(url("prof_frequencia", fq.g_mat.pk) + "?data=lixo").status_code == 400
    assert (
        c.get(url("prof_frequencia", fq.g_mat.pk) + "?data=2026-03-02&numero=x").status_code == 400
    )


def test_sessao_com_csrf_obrigatorio_para_escrever(fq):  # noqa: F811
    c = Client(enforce_csrf_checks=True)
    logar(c, fq.u.prof_a1)
    r = put(c, url("prof_frequencia", fq.g_mat.pk), corpo_freq(fq))
    assert r.status_code == 403 and not Frequencia.objects.exists()


def test_mfa_pendente_na_sessao_bloqueia(fq):  # noqa: F811
    c = Client()
    logar(c, fq.u.admin_a, mfa=False)
    assert c.get(url("prof_disciplinas")).status_code == 403


def test_so_vinculo_de_professor_conta_na_lista(fq):  # noqa: F811
    # Secretaria atribuída por engano como "professor" da grade não ganha o papel.
    from apps.estrutura_academica.models import TurmaDisciplina

    TurmaDisciplina.objects.filter(pk=fq.g_por.pk).update(professor=fq.sec_a1)
    assert api(fq.sec_a1).get(url("prof_disciplinas")).json()["total"] == 0


def test_estudantes_excluem_outra_turma_e_matriculas_encerradas(fq):  # noqa: F811
    from apps.estudantes.models import Estudante
    from apps.matriculas.services import encerrar_matricula, matricular

    type(fq.t_a1).objects.filter(pk__in=[fq.t_a1.pk, fq.t_a1_outra.pk]).update(vagas=30)

    def novo(nome):
        return Estudante.objects.create(
            rede=fq.rede_a, escola_cadastro=fq.a1, nome_completo=nome,
            data_nascimento=date(2015, 5, 5),
        )  # fmt: skip

    matricular(fq.sec_a1, novo("De Outra Turma").pk, fq.t_a1_outra.pk, data_inicio=SEGUNDA)
    saiu = matricular(fq.sec_a1, novo("Já Saiu").pk, fq.t_a1.pk, data_inicio=SEGUNDA)
    encerrar_matricula(fq.sec_a1, saiu.pk, "transferida", "mudou de cidade")
    nomes = {
        e["nome"]
        for e in api(fq.u.prof_a1).get(url("prof_estudantes", fq.g_mat.pk)).json()["resultados"]
    }
    assert nomes == {fq.joao.nome_completo, fq.maria.nome_completo}


def test_leitura_de_frequencia_nao_mistura_disciplinas(fq):  # noqa: F811
    from apps.estrutura_academica.models import TurmaDisciplina

    TurmaDisciplina.objects.filter(pk=fq.g_por.pk).update(professor=fq.u.prof_a1)
    c = api(fq.u.prof_a1)
    corpo = corpo_freq(fq, marcacoes=[{"matricula": fq.m_joao.pk, "situacao": "falta"}])
    assert put(c, url("prof_frequencia", fq.g_por.pk), corpo).status_code == 200
    lido = c.get(url("prof_frequencia", fq.g_mat.pk) + "?data=2026-03-02").json()
    assert lido["marcacoes"] == []


def test_auditoria_guarda_o_ip_da_requisicao(fq):  # noqa: F811
    put(api(fq.u.prof_a1), url("prof_frequencia", fq.g_mat.pk), corpo_freq(fq))
    assert RegistroAuditoria.objects.get(acao="frequencia.registrada").ip == "127.0.0.1"


def test_lote_acima_de_200_marcacoes_e_recusado(fq):  # noqa: F811
    marcacoes = [{"matricula": i, "situacao": "presente"} for i in range(1, 202)]
    r = put(
        api(fq.u.prof_a1), url("prof_frequencia", fq.g_mat.pk), corpo_freq(fq, marcacoes=marcacoes)
    )
    assert r.status_code == 400 and r.json()["codigo"] == "validacao"
