"""Uma renovação só vale se o refresh token AINDA estiver ativo na hora de gravar.

A biblioteca valida o token fora da transação. Se ele for revogado entre a validação e a gravação
(outra renovação, detecção de reuso ou revogação do aplicativo), ela emitia uma sessão nova mesmo
assim. Cada teste encaixa o evento concorrente exatamente nessa janela, sem depender de sorte.
"""

import pytest
from django.test import Client
from django.urls import reverse
from oauth2_provider.models import get_access_token_model, get_refresh_token_model

from apps.api.aplicativos import revogar_aplicativo
from apps.api.oauth import Validador
from tests.helpers import logar
from tests.test_api_oauth import _limpa_cache, app, autorizar, codigo_de, trocar  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401


@pytest.fixture
def pessoa(_esc_base):  # noqa: F811
    return _esc_base.u.prof_a1


@pytest.fixture
def sessao(pessoa, app):  # noqa: F811
    cliente = logar(Client(), pessoa)
    return trocar(app, codigo_de(autorizar(cliente, app))).json()


def _renovar(app, token):  # noqa: F811
    return Client().post(
        reverse("oauth2_provider:token"),
        {"grant_type": "refresh_token", "refresh_token": token, "client_id": app.client_id},
    )


def _entre_validar_e_gravar(monkeypatch, evento):
    """Roda `evento(refresh_token_validado)` uma única vez, logo após a primeira validação."""
    original = Validador.validate_refresh_token
    pendente = [evento]

    def validar(self, refresh_token, client, request, *args, **kwargs):
        ok = original(self, refresh_token, client, request, *args, **kwargs)
        if ok and pendente:
            pendente.pop()(request.refresh_token_instance)
        return ok

    monkeypatch.setattr(Validador, "validate_refresh_token", validar)


def _vivos(pessoa):
    renovacoes = get_refresh_token_model().objects.filter(user=pessoa, revoked__isnull=True)
    acessos = get_access_token_model().objects.filter(user=pessoa)
    return renovacoes.count(), acessos.count()


def _recusada(resposta):
    assert resposta.status_code == 400, resposta.content
    assert (
        resposta["Content-Type"] == "application/json" and resposta["Cache-Control"] == "no-store"
    )
    assert resposta.json()["error"] == "invalid_grant"
    assert "access_token" not in resposta.json()


@pytest.mark.django_db
def test_cadeia_revogada_por_reuso_no_meio_da_renovacao_nao_ressuscita(
    monkeypatch,
    pessoa,
    app,  # noqa: F811
    sessao,  # noqa: F811
):
    Renovacao = get_refresh_token_model()
    _entre_validar_e_gravar(monkeypatch, lambda rt: Renovacao.revoke_family(rt.token_family))
    _recusada(_renovar(app, sessao["refresh_token"]))
    assert _vivos(pessoa) == (0, 0)


@pytest.mark.django_db
def test_aplicativo_revogado_no_meio_da_renovacao_continua_revogado(
    monkeypatch,
    pessoa,
    app,  # noqa: F811
    sessao,  # noqa: F811
):
    _entre_validar_e_gravar(monkeypatch, lambda rt: revogar_aplicativo(pessoa, app.pk))
    _recusada(_renovar(app, sessao["refresh_token"]))
    assert _vivos(pessoa) == (0, 0)


@pytest.mark.django_db
def test_perder_para_outra_renovacao_recusa_e_derruba_a_cadeia(
    monkeypatch,
    pessoa,
    app,  # noqa: F811
    sessao,  # noqa: F811
):
    """Mesmo token usado duas vezes: tratamos como reuso (RFC 9700), igual ao caso sequencial."""
    vencedora = []
    _entre_validar_e_gravar(
        monkeypatch, lambda rt: vencedora.append(_renovar(app, sessao["refresh_token"]))
    )
    _recusada(_renovar(app, sessao["refresh_token"]))
    assert vencedora[0].status_code == 200
    assert _vivos(pessoa) == (0, 0)
    _recusada(_renovar(app, vencedora[0].json()["refresh_token"]))


@pytest.mark.django_db
def test_renovacoes_em_sequencia_continuam_funcionando(pessoa, app, sessao):  # noqa: F811
    token = sessao["refresh_token"]
    for _ in range(3):
        resposta = _renovar(app, token)
        assert resposta.status_code == 200, resposta.content
        token = resposta.json()["refresh_token"]
    assert _vivos(pessoa) == (1, 1)
