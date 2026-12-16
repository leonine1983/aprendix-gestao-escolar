"""Concorrência entre operações DIFERENTES (não só a mesma operação repetida), em PostgreSQL.

Cada teste roda várias rodadas com barreira para forçar a corrida e confere invariantes de
integridade, nunca um resultado específico de quem ganhou a corrida.
"""

import threading
from urllib.parse import urlencode  # noqa: F401

import pytest
from django.core.exceptions import ValidationError
from django.db import connection
from django.test import Client
from django.urls import reverse

from apps.avaliacao.fechamento import fechar_periodo
from apps.avaliacao.models import FechamentoPeriodo, Nota
from apps.avaliacao.services import lancar_nota
from tests.helpers import logar
from tests.test_api_oauth import REDIRECT, _limpa_cache, app, autorizar, codigo_de, trocar  # noqa: F401
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(
        connection.vendor != "postgresql", reason="concorrência real só no PostgreSQL"
    ),
]


def correr(tarefas):
    """Roda as tarefas em fios, liberadas juntas por uma barreira. Devolve os resultados."""
    barreira, saida = threading.Barrier(len(tarefas)), [None] * len(tarefas)

    def envolver(i, f):
        barreira.wait()
        try:
            saida[i] = f()
        except ValidationError as exc:
            saida[i] = f"recusado: {exc.messages[0]}"
        except Exception as exc:  # noqa: BLE001
            saida[i] = f"erro: {exc!r}"
        finally:
            connection.close()

    fios = [threading.Thread(target=envolver, args=(i, f)) for i, f in enumerate(tarefas)]
    for f in fios:
        f.start()
    for f in fios:
        f.join()
    return saida


@pytest.fixture
def fc(_av):  # noqa: F811
    _av.g_por.professor = _av.u.prof_a1
    _av.g_por.save()
    return _av


def preencher_menos_um(fc):
    """Todas as notas do período 1, menos a de João em Matemática."""
    for m in (fc.m_joao, fc.m_maria):
        for g in (fc.g_mat, fc.g_por):
            if (m, g) != (fc.m_joao, fc.g_mat):
                lancar_nota(fc.u.prof_a1, g.pk, m.pk, fc.p1.pk, 7)


def _fechar_sem_pendencias(fc):
    fechar_periodo(fc.u.gestor_a1, fc.t_a1.pk, fc.p1.pk)
    return "ok"


def _lancar_ultima(fc):
    lancar_nota(fc.u.prof_a1, fc.g_mat.pk, fc.m_joao.pk, fc.p1.pk, 9)
    return "ok"


def _fechar_confirmando(fc):
    fechar_periodo(fc.u.gestor_a1, fc.t_a1.pk, fc.p1.pk, permitir_pendencias=True)
    return "ok"


def test_fechar_periodo_e_lancar_a_ultima_nota_ao_mesmo_tempo(fc):
    """Se o período fechou SEM pendências, a última nota tem de existir; nunca fecha com a
    nota perdida nem aceita nota depois de fechado."""
    preencher_menos_um(fc)
    for rodada in range(8):
        Nota.objects.filter(matricula=fc.m_joao, turma_disciplina=fc.g_mat).delete()
        FechamentoPeriodo.objects.all().delete()
        r_lancar, r_fechar = correr(
            [
                lambda: _lancar_ultima(fc),
                lambda: _fechar_sem_pendencias(fc),
            ]
        )
        assert not r_lancar.startswith("erro") and not r_fechar.startswith("erro"), (
            r_lancar,
            r_fechar,
        )
        fechado = FechamentoPeriodo.objects.filter(periodo=fc.p1, estado="fechado").exists()
        existe = Nota.objects.filter(
            matricula=fc.m_joao, turma_disciplina=fc.g_mat, periodo=fc.p1
        ).exists()
        if fechado:
            assert existe, f"rodada {rodada}: período fechado sem a nota (fechou com pendência)"
        if r_lancar == "ok":
            assert existe
        else:
            assert not existe and fechado, f"rodada {rodada}: nota recusada sem período fechado"
        if r_fechar == "ok":
            assert r_lancar == "ok", f"rodada {rodada}: fechou sem pendências mas a nota falhou"


def test_fechar_com_pendencias_confirmadas_e_lancar_ao_mesmo_tempo(fc, monkeypatch):
    """Com `permitir_pendencias`, a nota ou entra ANTES do fechamento ou é recusada: nunca é
    gravada depois de fechado. A janela entre "o período está aberto" e "gravei a nota" é
    alargada de propósito (0,15 s) para a corrida acontecer de verdade e o teste não depender
    de sorte."""
    import time

    from apps.avaliacao import prazos

    original = prazos.exigir_lancamento_aberto_turma

    def lenta(*args, **kwargs):
        original(*args, **kwargs)
        time.sleep(0.15)  # ainda dentro da transação de quem lança

    monkeypatch.setattr(prazos, "exigir_lancamento_aberto_turma", lenta)
    for rodada in range(10):
        Nota.objects.all().delete()
        FechamentoPeriodo.objects.all().delete()
        r_lancar, r_fechar = correr([lambda: _lancar_ultima(fc), lambda: _fechar_confirmando(fc)])
        assert r_fechar == "ok", (rodada, r_fechar)
        nota = Nota.objects.filter(matricula=fc.m_joao, periodo=fc.p1).first()
        assert (nota is not None) == (r_lancar == "ok"), (rodada, r_lancar)
        fechamento = FechamentoPeriodo.objects.get(periodo=fc.p1, estado="fechado")
        if nota is not None:
            assert nota.atualizado_em <= fechamento.atualizado_em, (
                f"rodada {rodada}: nota gravada DEPOIS de o período fechar"
            )


def test_renovacao_simultanea_do_mesmo_token_gera_no_maximo_uma_nova_cadeia(fc, app):  # noqa: F811
    from oauth2_provider.models import get_refresh_token_model

    cliente = logar(Client(), fc.u.prof_a1)
    t = trocar(app, codigo_de(autorizar(cliente, app))).json()

    def renovar():
        r = Client().post(
            reverse("oauth2_provider:token"),
            {
                "grant_type": "refresh_token",
                "refresh_token": t["refresh_token"],
                "client_id": app.client_id,
            },
        )
        return r.status_code

    resultados = correr([renovar] * 6)
    erros = [r for r in resultados if not isinstance(r, int) or r >= 500]
    assert not erros, resultados
    assert resultados.count(200) <= 1, (
        f"o mesmo refresh token gerou {resultados.count(200)} sessões"
    )
    vivos = get_refresh_token_model().objects.filter(
        user=fc.u.prof_a1, application=app, revoked__isnull=True
    )
    assert vivos.count() <= 1, f"{vivos.count()} refresh tokens ativos na mesma cadeia"


def test_revogar_aplicativo_e_usar_o_token_ao_mesmo_tempo(fc, app):  # noqa: F811
    from oauth2_provider.models import get_access_token_model, get_refresh_token_model

    cliente = logar(Client(), fc.u.prof_a1)
    t = trocar(app, codigo_de(autorizar(cliente, app))).json()

    def usar():
        return (
            Client()
            .get(reverse("v1:perfil"), HTTP_AUTHORIZATION=f"Bearer {t['access_token']}")
            .status_code
        )

    def revogar():
        return (
            Client()
            .delete(
                reverse("v1:aplicativo", args=[app.pk]),
                HTTP_AUTHORIZATION=f"Bearer {t['access_token']}",
            )
            .status_code
        )

    resultados = correr([usar, revogar, usar])
    assert not [r for r in resultados if not isinstance(r, int) or r >= 500], resultados
    # depois da revogação, nada resta de ativo e o token não funciona mais
    assert not get_access_token_model().objects.filter(user=fc.u.prof_a1, application=app).exists()
    assert (
        not get_refresh_token_model()
        .objects.filter(user=fc.u.prof_a1, application=app, revoked__isnull=True)
        .exists()
    )
    assert usar() == 401


def test_revogar_aplicativo_e_renovar_ao_mesmo_tempo_nao_deixa_sessao(fc, app, monkeypatch):  # noqa: F811
    """Depois de revogar, nada do que a renovação concorrente tenha devolvido pode funcionar, e o
    aplicativo não pode continuar listado. A gravação é alargada para as duas se cruzarem."""
    import time

    from oauth2_provider.models import get_access_token_model

    from apps.api.aplicativos import aplicativos_do_usuario, revogar_aplicativo
    from apps.api.oauth import Validador

    original = Validador._save_bearer_token

    def lenta(self, *args, **kwargs):
        original(self, *args, **kwargs)
        time.sleep(0.15)  # tokens novos gravados, transação ainda aberta

    monkeypatch.setattr(Validador, "_save_bearer_token", lenta)
    cliente = logar(Client(), fc.u.prof_a1)

    def renovar(token):
        return Client().post(
            reverse("oauth2_provider:token"),
            {"grant_type": "refresh_token", "refresh_token": token, "client_id": app.client_id},
        )

    for rodada in range(8):
        t = trocar(app, codigo_de(autorizar(cliente, app))).json()

        def revogar(atraso=0.02 * (rodada % 4)):
            time.sleep(atraso)
            revogar_aplicativo(fc.u.prof_a1, app.pk)
            return "ok"

        resposta, revogacao = correr([lambda token=t["refresh_token"]: renovar(token), revogar])
        assert revogacao == "ok", (rodada, revogacao)
        assert resposta.status_code in (200, 400), (rodada, resposta)
        assert not get_access_token_model().objects.filter(user=fc.u.prof_a1).exists(), rodada
        assert not aplicativos_do_usuario(fc.u.prof_a1).exists(), rodada
        if resposta.status_code == 200:
            assert renovar(resposta.json()["refresh_token"]).status_code == 400, rodada
