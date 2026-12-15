"""Segurança em lote: IDOR/BOLA em TODAS as rotas com objeto, do portal e da API v1.

O teste enumera as rotas do projeto e FALHA se surgir uma rota nova sem classificação, para que
nenhuma fique sem verificação. Para cada rota com objeto, quem está fora do escopo (outra rede,
outra escola, sem vínculo, professor não atribuído) deve receber 403/404/405 para qualquer
método: nunca 200, nunca 400 (400 revelaria que passou da autorização e que o objeto existe) e
nunca 302 de sucesso. Um controle positivo garante que o id usado é válido (senão o 404 não
provaria nada).
"""

import json

import pytest
from django.test import Client
from django.urls import get_resolver, reverse

from apps.avaliacao.configuracao import configuracao_da_rede
from tests.helpers import logar, token_para, verificar
from tests.test_api_professor_avaliacoes import nova, pa  # noqa: F401
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_boletim import bo  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = pytest.mark.django_db

# nome da rota -> (chave do objeto, escopo OAuth se for da API)
OBJETO = {
    # portal
    "portal:indicadores": ("escola", None),
    "portal:ia": ("escola", None),
    "portal:ia_rede": ("rede", None),
    "portal:comunicados_escola": ("escola", None),
    "portal:comunicado": ("comunicado", None),
    "portal:planos_disciplina": ("grade", None),
    "portal:plano": ("plano", None),
    "portal:planejamento_escola": ("escola", None),
    "portal:confirmar_comunicado": ("comunicado", None),  # só POST
    "portal:turma": ("turma", None),
    "portal:frequencia": ("grade", None),
    "portal:notas": ("grade", None),
    "portal:configuracao_avaliacao": ("rede", None),
    "portal:escalas": ("rede", None),
    "portal:fechamento": ("turma", None),
    "portal:recuperacao": ("grade", None),
    "portal:escola_modelos": ("escola", None),
    "portal:modelo": ("modelo", None),
    "portal:simulador": ("modelo", None),
    "portal:modelos": ("ano", None),
    "portal:periodos": ("ano", None),
    "portal:avaliacoes": ("grade", None),
    "portal:notas_avaliacao": ("avaliacao", None),
    "portal:conceitos": ("grade", None),
    "portal:parecer": ("matricula", None),
    "portal:boletim": ("matricula", None),
    "portal:boletim_responsavel": ("matricula", None),
    "portal:boletim_aluno": ("matricula", None),
    # API v1
    "v1:prof_estudantes": ("grade", "professor"),
    "v1:prof_frequencia": ("grade", "professor"),
    "v1:prof_lancamento": ("grade", "professor"),
    "v1:prof_notas": ("grade", "professor"),
    "v1:prof_avaliacoes": ("grade", "professor"),
    "v1:prof_avaliacao": ("avaliacao", "professor"),
    "v1:prof_avaliacao_notas": ("avaliacao", "professor"),
    "v1:prof_recuperacao": ("grade", "professor"),
    "v1:prof_conselho": ("grade", "professor"),
    "v1:prof_parecer": ("matricula", "professor"),
    "v1:prof_conceitos": ("grade", "professor"),
    "v1:prof_calendario": ("grade", "professor"),
    "v1:resp_boletim": ("matricula", "responsavel"),
    "v1:resp_frequencia": ("matricula", "responsavel"),
    "v1:resp_calendario": ("matricula", "responsavel"),
    "v1:aluno_boletim": ("matricula", "aluno"),
    "v1:aluno_frequencia": ("matricula", "aluno"),
    "v1:aluno_calendario": ("matricula", "aluno"),
    "v1:aplicativo": ("aplicativo", "perfil"),
    "v1:aluno_comunicado_leitura": ("comunicado", "aluno"),
    "v1:resp_comunicado_leitura": ("comunicado", "responsavel"),
    "v1:prof_planos": ("grade", "professor"),
    "v1:prof_plano": ("plano", "professor"),
    "v1:prof_plano_publicar": ("plano", "professor"),
}
# Rotas sem objeto de terceiros (listam só o que é do próprio usuário) ou públicas por desenho.
SEM_OBJETO = {
    "portal:inicio", "portal:painel", "portal:plataforma_ia", "portal:caixa_comunicados", "portal:guia", "portal:licao", "v1:saude", "v1:perfil", "v1:esquema",
    "v1:prof_disciplinas", "v1:prof_pendencias", "v1:resp_estudantes", "v1:aplicativos",
    "v1:aluno_matriculas", "v1:aluno_comunicados", "v1:resp_comunicados",
}  # fmt: skip
OUTRAS_APPS = {"identidade", "instituicoes", "oauth2_provider"}  # cobertas por testes próprios


def rotas_do_projeto():
    nomes = set()

    def varrer(padroes, ns):
        for p in padroes:
            if hasattr(p, "url_patterns"):
                novo = f"{ns}{p.namespace}:" if p.namespace else ns
                varrer(p.url_patterns, novo)
            elif p.name and ns.split(":")[0] in ("portal", "v1"):
                nomes.add(f"{ns}{p.name}")

    varrer(get_resolver().url_patterns, "")
    return nomes


def test_toda_rota_do_portal_e_da_api_esta_classificada():
    from apps.portal import urls as portal_urls  # noqa: F401  (garante o namespace)

    achadas = set()
    for ns in ("portal", "v1"):
        resolver = get_resolver().namespace_dict.get(ns)
        assert resolver, f"namespace {ns} não encontrado"
        for p in resolver[1].url_patterns:
            if getattr(p, "name", None):
                achadas.add(f"{ns}:{p.name}")
    nao_classificadas = achadas - set(OBJETO) - SEM_OBJETO
    assert not nao_classificadas, (
        f"Rotas novas sem classificação de segurança: {sorted(nao_classificadas)}. "
        "Adicione em OBJETO (com o objeto a proteger) ou em SEM_OBJETO."
    )
    assert set(OBJETO) <= achadas, f"Rotas classificadas que não existem: {set(OBJETO) - achadas}"


@pytest.fixture
def mundo(bo, pa):  # noqa: F811
    from datetime import timedelta

    from django.utils import timezone
    from oauth2_provider.models import get_access_token_model, get_application_model

    from apps.avaliacao.models import ModeloAvaliacao
    from apps.estrutura_academica.models import Turma

    resposta = nova(pa)
    assert resposta.status_code == 201, resposta.content
    avaliacao_id = resposta.json()["id"]
    modelo = ModeloAvaliacao.objects.filter(rede=bo.rede_a).first()
    from apps.instituicoes.models import Rede  # noqa: F401

    # aplicativo EXCLUSIVO do dono (token_para reaproveita um app comum a todos os usuários)
    aplicativo = get_application_model().objects.create(
        name="App do dono",
        client_type="public",
        authorization_grant_type="authorization-code",
        redirect_uris="https://exemplo.invalid/cb",
    )
    get_access_token_model().objects.create(
        user=bo.u.prof_a1,
        application=aplicativo,
        token="token-do-dono-somente-teste",
        expires=timezone.now() + timedelta(minutes=15),
        scope="perfil",
    )
    from apps.estudantes.services import associar_conta_aluno
    from apps.identidade.models import Usuario

    bo.conta_joao = Usuario.objects.create_user(email="joao.rotas@exemplo.invalid")
    bo.conta_maria = Usuario.objects.create_user(email="maria.rotas@exemplo.invalid")
    associar_conta_aluno(bo.u.gestor_a1, bo.joao.pk, bo.conta_joao.pk)
    associar_conta_aluno(bo.u.gestor_a1, bo.maria.pk, bo.conta_maria.pk)
    from apps.comunicados.services import publicar

    comunicado = publicar(bo.u.gestor_a1, bo.a1.pk, "Aviso", "Texto do aviso.")
    from datetime import date

    from apps.planejamento.services import criar as criar_plano

    plano = criar_plano(
        bo.u.prof_a1,
        bo.g_mat.pk,
        date(2026, 5, 4),
        "Tema",
        "Objetivos",
        "Atividades",
        publicar=True,
    )
    bo.ids = {
        "comunicado": comunicado.pk,
        "plano": plano.pk,
        "escola": bo.a1.pk,
        "rede": bo.rede_a.pk,
        "turma": bo.t_a1.pk,
        "grade": bo.g_mat.pk,
        "matricula": bo.m_joao.pk,
        "ano": bo.ano.pk,
        "avaliacao": avaliacao_id,
        "modelo": modelo.pk,
        "aplicativo": aplicativo.pk,
    }
    assert Turma.objects.filter(pk=bo.t_a1.pk).exists()
    configuracao_da_rede(bo.rede_a.pk)
    return bo


def _cliente_portal(usuario):
    return logar(Client(), usuario)


def _cliente_api(usuario, escopo):
    c = Client()
    c.defaults["HTTP_AUTHORIZATION"] = f"Bearer {token_para(usuario, escopo)}"
    return c


def _chamar(cliente, url, metodo):
    if metodo == "get":
        return cliente.get(url)
    return getattr(cliente, metodo)(url, json.dumps({}), content_type="application/json")


METODOS_PORTAL = ("get", "post")
METODOS_API = ("get", "post", "put", "patch", "delete")


@pytest.mark.parametrize("rota", sorted(OBJETO))
def test_quem_esta_fora_do_escopo_nunca_chega_ao_objeto(rota, mundo):
    chave, escopo = OBJETO[rota]
    url = reverse(rota, args=[mundo.ids[chave]])
    intrusos = {
        "gestor_de_outra_rede": mundo.u.gestor_b1,
        "gestor_de_outra_escola": mundo.gestor_a2,
        "sem_vinculo": verificar(mundo.u.sem_vinculo),
    }
    if chave in ("grade", "avaliacao", "matricula", "turma", "plano") and escopo != "responsavel":
        intrusos["professor_nao_atribuido"] = mundo.prof2
    if (escopo == "aluno" and chave != "comunicado") or rota == "portal:boletim_aluno":
        intrusos["outro_aluno"] = mundo.conta_maria
    metodos = METODOS_API if escopo else METODOS_PORTAL
    for rotulo, usuario in intrusos.items():
        cliente = _cliente_api(usuario, escopo) if escopo else _cliente_portal(verificar(usuario))
        for metodo in metodos:
            r = _chamar(cliente, url, metodo)
            assert r.status_code in (403, 404, 405), (
                f"{rota} {metodo.upper()} como {rotulo}: {r.status_code} (esperado 403/404/405)"
            )
            if r.status_code == 200:  # pragma: no cover - o assert acima já barra
                raise AssertionError("vazou")


@pytest.mark.parametrize("rota", sorted(OBJETO))
def test_sem_login_nunca_chega_ao_objeto(rota, mundo):
    chave, escopo = OBJETO[rota]
    url = reverse(rota, args=[mundo.ids[chave]])
    for metodo in METODOS_API if escopo else METODOS_PORTAL:
        r = _chamar(Client(), url, metodo)
        assert r.status_code in (302, 401, 403, 405), f"{rota} {metodo.upper()}: {r.status_code}"
        if r.status_code == 302:
            assert "/entrar/" in r["Location"], (rota, r["Location"])


@pytest.mark.parametrize("rota", sorted(OBJETO))
def test_controle_positivo_o_id_usado_e_valido(rota, mundo):
    """Quem tem direito enxerga o objeto: prova que os 404 acima vêm da autorização."""
    chave, escopo = OBJETO[rota]
    url = reverse(rota, args=[mundo.ids[chave]])
    if escopo == "aluno":
        cliente = _cliente_api(mundo.conta_joao, "aluno")
    elif escopo == "responsavel":
        cliente = _cliente_api(mundo.mae, "responsavel")
    elif rota == "portal:boletim_aluno":
        cliente = _cliente_portal(mundo.conta_joao)
    elif rota == "portal:boletim_responsavel":
        cliente = _cliente_portal(mundo.mae)
    elif escopo == "perfil":
        cliente = _cliente_api(mundo.u.prof_a1, "perfil")
    elif escopo:
        cliente = _cliente_api(mundo.u.prof_a1, escopo)
    else:
        cliente = _cliente_portal(mundo.u.admin_a)
    r = cliente.get(url)
    assert r.status_code not in (403, 404), f"{rota}: dono recebeu {r.status_code}"
