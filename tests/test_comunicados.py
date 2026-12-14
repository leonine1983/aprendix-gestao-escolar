"""Comunicados: publicação, escopo, histórico, confirmação de leitura e isolamento."""

# ruff: noqa: F811
import json
from types import SimpleNamespace

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404

from apps.auditoria.models import RegistroAuditoria
from apps.comunicados import services as sv
from apps.comunicados.models import Comunicado, ComunicadoVersao, LeituraComunicado
from apps.estudantes.models import Estudante
from apps.estudantes.services import associar_conta_aluno
from apps.identidade.models import Usuario
from apps.instituicoes.models import Papel, Vinculo
from apps.matriculas.services import matricular
from tests.helpers import verificar
from tests.test_aluno import _av, _esc_base, _fq, al, bo  # noqa: F401
from tests.test_matriculas import NASC

pytestmark = pytest.mark.django_db


@pytest.fixture
def mu(al):
    """`al` + aluna em outra turma da mesma escola, aluno de outra escola e professor sem grade."""
    x = SimpleNamespace(**vars(al))
    lia = Estudante.objects.create(
        rede=x.rede_a, escola_cadastro=x.a1, nome_completo="Lia Fictícia", data_nascimento=NASC
    )
    matricular(x.sec_a1, lia.pk, x.t_a1_outra.pk)
    x.conta_lia = Usuario.objects.create_user(email="lia.com@exemplo.invalid")
    associar_conta_aluno(x.u.gestor_a1, lia.pk, x.conta_lia.pk)
    teo = Estudante.objects.create(
        rede=x.rede_a, escola_cadastro=x.a2, nome_completo="Téo Fictício", data_nascimento=NASC
    )
    matricular(x.gestor_a2, teo.pk, x.t_a2.pk)
    x.conta_teo = Usuario.objects.create_user(email="teo.com@exemplo.invalid")
    associar_conta_aluno(x.gestor_a2, teo.pk, x.conta_teo.pk)
    x.prof_sem_grade = Usuario.objects.create_user(email="prof.sg@exemplo.invalid")
    Vinculo.objects.create(
        usuario=x.prof_sem_grade, papel=Papel.PROFESSOR, rede=x.rede_a, escola=x.a1
    )
    verificar(x.prof_sem_grade)
    return x


def pub(x, quem=None, turma=None, titulo="Reunião", corpo="Sexta, 19h."):
    return sv.publicar(
        quem or x.u.gestor_a1, x.a1.pk, titulo, corpo, turma_id=turma.pk if turma else None
    )


def ids(itens):
    return {c.pk for c, _ in itens}


# --- Quem publica ------------------------------------------------------------------------------


@pytest.mark.parametrize("papel", ["gestor_a1", "admin_a"])
def test_gestao_publica_para_a_escola_e_turma(mu, papel):
    quem = getattr(mu.u, papel)
    assert pub(mu, quem).turma_id is None
    assert pub(mu, quem, mu.t_a1).turma_id == mu.t_a1.pk


def test_secretaria_publica_para_a_escola(mu):
    assert pub(mu, mu.sec_a1).pk


def test_professor_publica_so_para_turma_em_que_leciona(mu):
    assert pub(mu, mu.u.prof_a1, mu.t_a1).pk
    with pytest.raises(PermissionDenied):
        pub(mu, mu.u.prof_a1)  # escola toda: não
    with pytest.raises(PermissionDenied):
        pub(mu, mu.u.prof_a1, mu.t_a1_outra)  # não é professor dessa turma
    with pytest.raises(PermissionDenied):
        pub(mu, mu.prof_sem_grade, mu.t_a1)  # papel sem atribuição na turma


def test_sem_vinculo_ou_de_outra_rede_recebe_404_e_alunos_nao_publicam(mu):
    for quem in (mu.u.gestor_b1, mu.gestor_a2, mu.u.sem_vinculo):
        with pytest.raises(Http404):
            pub(mu, quem)
    for conta in (mu.conta_joao, mu.mae):
        with pytest.raises(Http404):
            pub(mu, conta)
    assert not Comunicado.objects.exists()


def test_turma_de_outra_escola_e_404(mu):
    with pytest.raises(Http404):
        sv.publicar(mu.u.gestor_a1, mu.a1.pk, "t", "c", turma_id=mu.t_a2.pk)
    with pytest.raises(Http404):
        sv.publicar(mu.u.gestor_a1, mu.a1.pk, "t", "c", turma_id="x")


def test_mfa_pendente_barra_a_equipe(mu):
    sem_mfa = Usuario.objects.get(pk=mu.u.gestor_a1.pk)
    with pytest.raises(PermissionDenied):
        pub(mu, sem_mfa)


@pytest.mark.parametrize(
    ("titulo", "corpo"),
    [("", "x"), ("  ", "x"), ("t", ""), ("t" * 121, "x"), ("t", "c" * 5001), (None, "x"), ("t", 5)],
)
def test_validacao_do_texto(mu, titulo, corpo):
    with pytest.raises(ValidationError):
        pub(mu, titulo=titulo, corpo=corpo)
    assert not Comunicado.objects.exists()


def test_texto_limpa_controles_e_guarda_html_como_texto(mu):
    c = pub(mu, titulo="a\x00b", corpo="<script>alert(1)</script>\x07ok")
    assert c.titulo == "ab" and c.corpo == "<script>alert(1)</script>ok"


def test_publicar_cria_versao_1_e_audita_so_ids_e_tamanho(mu):
    c = pub(mu, corpo="Segredo escolar 123")
    v = c.versoes.get()
    assert (v.numero, v.titulo, v.corpo) == (1, c.titulo, c.corpo)
    r = RegistroAuditoria.objects.get(acao="comunicado.publicado")
    assert r.contexto == {"turma_id": None, "tamanho": len("Segredo escolar 123")}
    assert "Segredo" not in json.dumps([r.antes, r.depois, r.contexto])


# --- Quem recebe -------------------------------------------------------------------------------


def test_escola_toda_chega_a_alunos_e_responsaveis_da_escola_e_so_a_eles(mu):
    c = pub(mu)
    for conta in (mu.conta_joao, mu.conta_maria, mu.conta_lia, mu.mae):
        assert c.pk in ids(sv.caixa_de_entrada(conta))
    for conta in (mu.conta_teo, mu.u.prof_a1, mu.u.gestor_a1, mu.u.sem_vinculo):
        assert c.pk not in ids(sv.caixa_de_entrada(conta))


def test_comunicado_de_turma_chega_so_a_turma(mu):
    c = pub(mu, turma=mu.t_a1)
    assert c.pk in ids(sv.caixa_de_entrada(mu.conta_joao))
    assert c.pk in ids(sv.caixa_de_entrada(mu.mae))
    assert c.pk not in ids(sv.caixa_de_entrada(mu.conta_lia))  # outra turma da mesma escola
    assert c.pk not in ids(sv.caixa_de_entrada(mu.conta_teo))


def test_matricula_que_nao_esta_ativa_nao_recebe(mu):
    from apps.matriculas.models import Matricula, Situacao

    c = pub(mu)
    Matricula.objects.filter(pk=mu.m_joao.pk).update(
        situacao=Situacao.CANCELADA, data_fim=mu.m_joao.data_inicio
    )
    assert c.pk not in ids(sv.caixa_de_entrada(mu.conta_joao))
    assert c.pk not in ids(sv.caixa_de_entrada(mu.mae))


def test_arquivado_sai_da_caixa_de_entrada(mu):
    c = pub(mu)
    sv.arquivar(mu.u.gestor_a1, c.pk)
    assert sv.caixa_de_entrada(mu.conta_joao) == []
    with pytest.raises(Http404):
        sv.obter_para_destinatario(mu.conta_joao, c.pk)


def test_conta_inativa_ou_anonima_nao_recebe(mu):
    from django.contrib.auth.models import AnonymousUser

    pub(mu)
    assert sv.caixa_de_entrada(AnonymousUser()) == [] and sv.caixa_de_entrada(None) == []
    Usuario.objects.filter(pk=mu.conta_joao.pk).update(is_active=False)
    mu.conta_joao.refresh_from_db()
    assert sv.caixa_de_entrada(mu.conta_joao) == []


# --- Leitura -----------------------------------------------------------------------------------


def test_confirmar_leitura_e_idempotente_e_por_conta(mu):
    c = pub(mu)
    sv.confirmar_leitura(mu.conta_joao, c.pk)
    sv.confirmar_leitura(mu.conta_joao, c.pk)
    assert LeituraComunicado.objects.filter(comunicado=c).count() == 1
    estados = dict((x.pk, e) for x, e in sv.caixa_de_entrada(mu.conta_joao))
    assert estados[c.pk] == "lida"
    assert dict((x.pk, e) for x, e in sv.caixa_de_entrada(mu.mae))[c.pk] == "nova"


def test_nao_confirma_o_que_nao_recebeu(mu):
    c = pub(mu, turma=mu.t_a1)
    for conta in (mu.conta_lia, mu.conta_teo, mu.u.prof_a1, mu.u.gestor_a1):
        with pytest.raises(Http404):
            sv.confirmar_leitura(conta, c.pk)
    with pytest.raises(Http404):
        sv.confirmar_leitura(mu.conta_joao, "x")
    assert not LeituraComunicado.objects.exists()


def test_edicao_cria_versao_e_volta_a_pendente(mu):
    c = pub(mu)
    sv.confirmar_leitura(mu.conta_joao, c.pk)
    c = sv.editar(mu.u.gestor_a1, c.pk, "Reunião (nova data)", "Sábado, 9h.")
    assert c.versao == 2 and [v.numero for v in c.versoes.all()] == [1, 2]
    assert c.versoes.get(numero=1).corpo == "Sexta, 19h."  # histórico preservado
    assert dict((x.pk, e) for x, e in sv.caixa_de_entrada(mu.conta_joao))[c.pk] == "atualizada"
    sv.confirmar_leitura(mu.conta_joao, c.pk)
    assert LeituraComunicado.objects.get().versao == 2
    assert dict((x.pk, e) for x, e in sv.caixa_de_entrada(mu.conta_joao))[c.pk] == "lida"


def test_edicao_sem_mudanca_nao_cria_versao(mu):
    c = pub(mu)
    sv.editar(mu.u.gestor_a1, c.pk, c.titulo, c.corpo)
    assert ComunicadoVersao.objects.count() == 1 and Comunicado.objects.get().versao == 1


def test_versoes_sao_imutaveis(mu):
    v = pub(mu).versoes.get()
    v.corpo = "adulterado"
    with pytest.raises(ValidationError):
        v.save()
    with pytest.raises(ValidationError):
        v.delete()
    assert ComunicadoVersao.objects.get().corpo == "Sexta, 19h."


# --- Gestão do comunicado ----------------------------------------------------------------------


def test_so_autor_ou_equipe_gestora_edita_arquiva_e_acompanha(mu):
    c = pub(mu, mu.u.prof_a1, mu.t_a1)
    sv.editar(mu.u.prof_a1, c.pk, "t", "c")  # o autor
    sv.editar(mu.sec_a1, c.pk, "t2", "c2")  # secretaria
    sv.acompanhamento(mu.u.gestor_a1, c.pk)
    with pytest.raises(PermissionDenied):
        sv.editar(mu.prof_sem_grade, c.pk, "x", "y")  # colega sem relação com o aviso
    with pytest.raises(PermissionDenied):
        sv.arquivar(mu.prof_sem_grade, c.pk)
    with pytest.raises(PermissionDenied):
        sv.acompanhamento(mu.prof_sem_grade, c.pk)
    for fora in (mu.u.gestor_b1, mu.gestor_a2, mu.conta_joao, mu.mae):
        for acao in (
            lambda u: sv.editar(u, c.pk, "x", "y"),
            lambda u: sv.arquivar(u, c.pk),
            lambda u: sv.acompanhamento(u, c.pk),
            lambda u: sv.historico(u, c.pk),
        ):
            with pytest.raises(Http404):
                acao(fora)


def test_autor_que_perdeu_a_atribuicao_nao_edita_mais(mu):
    from apps.estrutura_academica.models import TurmaDisciplina

    c = pub(mu, mu.u.prof_a1, mu.t_a1)
    TurmaDisciplina.objects.filter(turma=mu.t_a1).update(professor=None)
    with pytest.raises(PermissionDenied):
        sv.editar(mu.u.prof_a1, c.pk, "x", "y")


def test_arquivado_nao_edita_e_arquivar_e_idempotente(mu):
    c = pub(mu)
    sv.arquivar(mu.u.gestor_a1, c.pk)
    sv.arquivar(mu.u.gestor_a1, c.pk)
    assert RegistroAuditoria.objects.filter(acao="comunicado.arquivado").count() == 1
    with pytest.raises(ValidationError):
        sv.editar(mu.u.gestor_a1, c.pk, "x", "y")


def test_acompanhamento_mostra_quem_confirmou_na_versao_atual(mu):
    c = pub(mu, turma=mu.t_a1)
    sv.confirmar_leitura(mu.conta_joao, c.pk)
    sv.confirmar_leitura(mu.mae, c.pk)
    _, linhas, total = sv.acompanhamento(mu.u.gestor_a1, c.pk)
    por_nome = {linha["estudante"]: linha for linha in linhas}
    assert total == 2 and set(por_nome) == {"João Fictício", "Maria Fictícia"}
    assert por_nome["João Fictício"] == {
        "estudante": "João Fictício",
        "aluno_confirmou": True,
        "responsavel_confirmou": True,
    }
    assert por_nome["Maria Fictícia"]["aluno_confirmou"] is False
    assert por_nome["Maria Fictícia"]["responsavel_confirmou"] is None  # sem responsável com conta
    sv.editar(mu.u.gestor_a1, c.pk, "t", "novo texto")
    _, linhas, _ = sv.acompanhamento(mu.u.gestor_a1, c.pk)
    assert all(not linha["aluno_confirmou"] for linha in linhas)


def test_listagem_da_equipe_respeita_escopo(mu):
    c = pub(mu)
    _, qs = sv.da_escola(mu.u.prof_a1, mu.a1.pk)
    assert c.pk in {x.pk for x in qs}
    for fora in (mu.u.gestor_b1, mu.gestor_a2, mu.conta_joao):
        with pytest.raises(Http404):
            sv.da_escola(fora, mu.a1.pk)
    sv.arquivar(mu.u.gestor_a1, c.pk)
    assert not sv.da_escola(mu.u.prof_a1, mu.a1.pk)[1].exists()
    assert sv.da_escola(mu.u.prof_a1, mu.a1.pk, incluir_arquivados=True)[1].exists()


def test_leitura_simultanea_nao_duplica(mu):
    c = pub(mu)
    sv.confirmar_leitura(mu.conta_joao, c.pk)
    LeituraComunicado.objects.filter(comunicado=c).update(versao=0)
    sv.confirmar_leitura(mu.conta_joao, c.pk)
    assert LeituraComunicado.objects.get().versao == 1


# --- Telas -------------------------------------------------------------------------------------


def _cli(usuario):
    from django.test import Client

    from tests.helpers import logar

    return logar(Client(), usuario)


def test_tela_equipe_publica_edita_e_arquiva(mu):
    from django.urls import reverse

    cli = _cli(mu.u.gestor_a1)
    r = cli.post(
        reverse("portal:comunicados_escola", args=[mu.a1.pk]),
        {"titulo": "<b>Oi</b>", "corpo": "<script>x</script>", "turma": ""},
    )
    assert r.status_code == 302
    c = Comunicado.objects.get()
    pagina = cli.get(reverse("portal:comunicado", args=[c.pk])).content.decode()
    assert "<script>x</script>" not in pagina and "&lt;script&gt;x&lt;/script&gt;" in pagina
    cli.post(reverse("portal:comunicado", args=[c.pk]), {"titulo": "Novo", "corpo": "Texto"})
    assert Comunicado.objects.get().versao == 2
    cli.post(reverse("portal:comunicado", args=[c.pk]), {"acao": "arquivar"})
    assert Comunicado.objects.get().arquivado_em


def test_tela_mostra_erro_de_validacao_sem_publicar(mu):
    from django.urls import reverse

    r = _cli(mu.u.gestor_a1).post(
        reverse("portal:comunicados_escola", args=[mu.a1.pk]), {"titulo": "", "corpo": "x"}
    )
    assert r.status_code == 200 and not Comunicado.objects.exists()


def test_professor_ve_e_publica_so_na_propria_turma_pela_tela(mu):
    from django.urls import reverse

    cli = _cli(mu.u.prof_a1)
    url = reverse("portal:comunicados_escola", args=[mu.a1.pk])
    r = cli.post(url, {"titulo": "t", "corpo": "c", "turma": ""})
    assert r.status_code == 200 and not Comunicado.objects.exists()
    r = cli.post(url, {"titulo": "t", "corpo": "c", "turma": str(mu.t_a1.pk)})
    assert r.status_code == 302 and Comunicado.objects.count() == 1


def test_caixa_e_confirmacao_pela_tela(mu):
    from django.urls import reverse

    c = pub(mu)
    cli = _cli(mu.conta_joao)
    assert "Nova" in cli.get(reverse("portal:caixa_comunicados")).content.decode()
    r = cli.post(reverse("portal:confirmar_comunicado", args=[c.pk]))
    assert r.status_code == 302 and LeituraComunicado.objects.count() == 1
    assert "Confirmar leitura" not in cli.get(reverse("portal:caixa_comunicados")).content.decode()
    assert cli.get(reverse("portal:confirmar_comunicado", args=[c.pk])).status_code == 405


def test_caixa_nega_a_quem_nao_e_destinatario_e_confirmacao_alheia_404(mu):
    from django.urls import reverse

    c = pub(mu, turma=mu.t_a1)
    assert _cli(mu.u.prof_a1).get(reverse("portal:caixa_comunicados")).status_code == 404
    r = _cli(mu.conta_teo).post(reverse("portal:confirmar_comunicado", args=[c.pk]))
    assert r.status_code == 404 and not LeituraComunicado.objects.exists()
    r = _cli(mu.conta_lia).post(reverse("portal:confirmar_comunicado", args=[c.pk]))
    assert r.status_code == 404


def test_painel_oferece_os_atalhos_certos(mu):
    from django.urls import reverse

    url = reverse("portal:painel")
    assert "Ver comunicados" in _cli(mu.conta_joao).get(url).content.decode()
    assert "Ver comunicados" not in _cli(mu.u.gestor_a1).get(url).content.decode()
    assert "Comunicados da escola" in _cli(mu.u.gestor_a1).get(url).content.decode()


def test_historico_exige_poder_de_gestao(mu):
    c = pub(mu, mu.u.prof_a1, mu.t_a1)
    assert len(sv.historico(mu.u.prof_a1, c.pk)[1]) == 1
    with pytest.raises(PermissionDenied):
        sv.historico(mu.prof_sem_grade, c.pk)


def test_acompanhamento_limita_as_linhas_mas_informa_o_total(mu, monkeypatch):
    c = pub(mu, turma=mu.t_a1)
    monkeypatch.setattr(sv, "LIMITE_ACOMPANHAMENTO", 1)
    _, linhas, total = sv.acompanhamento(mu.u.gestor_a1, c.pk)
    assert len(linhas) == 1 and total == 2
