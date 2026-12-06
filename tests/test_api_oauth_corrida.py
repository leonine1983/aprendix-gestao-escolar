"""Renovação concorrente do mesmo token: resposta 400 do RFC, nunca 500 (ver oauth_urls)."""

import json

import pytest
from django.core.exceptions import ObjectDoesNotExist
from django.db import IntegrityError
from django.test import RequestFactory

from apps.api.oauth_urls import sem_erro_de_corrida


@pytest.mark.parametrize("erro", [ObjectDoesNotExist("sumiu"), IntegrityError("duplicado")])
def test_registro_que_sumiu_ou_duplicou_vira_invalid_grant(erro):
    def view(request):
        raise erro

    r = sem_erro_de_corrida(view)(RequestFactory().post("/api/oauth/token/"))
    assert r.status_code == 400 and r["Cache-Control"] == "no-store" and r["Pragma"] == "no-cache"
    assert json.loads(r.content)["error"] == "invalid_grant"
    assert "sumiu" not in r.content.decode() and "duplicado" not in r.content.decode()


def test_outros_erros_continuam_sendo_erro_e_resposta_normal_passa():
    def quebrada(request):
        raise RuntimeError("bug de verdade")

    with pytest.raises(RuntimeError):
        sem_erro_de_corrida(quebrada)(RequestFactory().post("/"))
    from django.http import HttpResponse

    ok = sem_erro_de_corrida(lambda request: HttpResponse("ok", status=200))
    assert ok(RequestFactory().post("/")).status_code == 200
