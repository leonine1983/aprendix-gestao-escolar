# ruff: noqa: F811
"""Segurança web em lote: CSRF, XSS, CSP e sessão em TODAS as rotas do portal e da API.

Usa o mesmo cadastro (`mundo`) e a mesma classificação de rotas de `test_seguranca_rotas`; por
isso uma rota nova sem classificação já derruba o teste de lá antes de chegar aqui.
"""

import re
from datetime import timedelta

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from apps.auditoria.models import RegistroAuditoria
from tests.helpers import logar
from tests.test_api_professor_avaliacoes import nova, pa  # noqa: F401
from tests.test_avaliacao import av as _av  # noqa: F401
from tests.test_boletim import bo  # noqa: F401
from tests.test_frequencia import fq as _fq  # noqa: F401
from tests.test_matriculas import esc as _esc_base  # noqa: F401
from tests.test_seguranca_rotas import OBJETO, mundo  # noqa: F401

pytestmark = pytest.mark.django_db

PAYLOAD = "<script>alert(1)</script>"
SO_POST = {"portal:confirmar_comunicado"}  # GET devolve 405; coberto em test_comunicados
PORTAL_COM_OBJETO = sorted(r for r in OBJETO if r.startswith("portal:") and r not in SO_POST)
PORTAL_POST = sorted(r for r in OBJETO if r.startswith("portal:"))
API_COM_OBJETO = sorted(r for r in OBJETO if r.startswith("v1:"))


def _url(mundo, rota):
    chave, _ = OBJETO[rota]
    return reverse(rota, args=[mundo.ids[chave]])


@pytest.mark.parametrize("rota", PORTAL_POST)
def test_post_sem_token_csrf_e_recusado_e_nada_muda(rota, mundo):
    cliente = logar(Client(enforce_csrf_checks=True), mundo.u.admin_a)
    antes = RegistroAuditoria.objects.count()
    r = cliente.post(_url(mundo, rota), {"qualquer": "coisa"})
    assert r.status_code == 403, f"{rota}: POST sem CSRF devolveu {r.status_code}"
    assert RegistroAuditoria.objects.count() == antes, f"{rota}: gravou auditoria sem CSRF"


@pytest.mark.parametrize("rota", PORTAL_POST)
def test_post_com_token_csrf_errado_e_recusado(rota, mundo):
    cliente = logar(Client(enforce_csrf_checks=True), mundo.u.admin_a)
    cliente.get(reverse("portal:painel"))
    r = cliente.post(_url(mundo, rota), {"csrfmiddlewaretoken": "x" * 64})
    assert r.status_code == 403, f"{rota}: {r.status_code}"


@pytest.mark.parametrize("rota", API_COM_OBJETO)
def test_api_por_sessao_exige_csrf_em_toda_escrita(rota, mundo):
    """A API aceita sessão (SessaoApi) e então a escrita precisa do token CSRF."""
    cliente = logar(Client(enforce_csrf_checks=True), mundo.u.prof_a1)
    url = _url(mundo, rota)
    antes = RegistroAuditoria.objects.count()
    for metodo in ("post", "put", "patch", "delete"):
        r = getattr(cliente, metodo)(url, "{}", content_type="application/json")
        assert r.status_code in (403, 405), f"{rota} {metodo}: {r.status_code}"
    assert RegistroAuditoria.objects.count() == antes


def test_api_sem_credencial_devolve_401(mundo):
    for rota in API_COM_OBJETO:
        r = Client().get(_url(mundo, rota))
        assert r.status_code == 401, f"{rota}: {r.status_code}"


def _dono_da_pagina(mundo, rota):
    if rota == "portal:boletim_aluno":
        return mundo.conta_joao
    return mundo.mae if rota == "portal:boletim_responsavel" else mundo.u.admin_a


@pytest.mark.parametrize("rota", PORTAL_COM_OBJETO)
def test_nomes_com_html_saem_escapados_em_todas_as_paginas(rota, mundo):
    from apps.estrutura_academica.models import Disciplina, Turma
    from apps.estudantes.models import Estudante
    from apps.instituicoes.models import Escola, Rede

    Rede.objects.filter(pk=mundo.rede_a.pk).update(nome="R" + PAYLOAD)
    for n, e in enumerate(Escola.objects.filter(rede=mundo.rede_a)):
        Escola.objects.filter(pk=e.pk).update(nome=f"E{n}" + PAYLOAD)
    Turma.objects.filter(pk=mundo.t_a1.pk).update(nome=PAYLOAD)
    for n, d in enumerate(Disciplina.objects.all()):
        Disciplina.objects.filter(pk=d.pk).update(nome=f"D{n}" + PAYLOAD)
    for n, e in enumerate(Estudante.objects.all()):
        Estudante.objects.filter(pk=e.pk).update(nome_completo=f"N{n}" + PAYLOAD)
    usuario = _dono_da_pagina(mundo, rota)
    r = logar(Client(), usuario).get(_url(mundo, rota))
    assert r.status_code == 200, f"{rota}: {r.status_code}"
    html = r.content.decode()
    assert PAYLOAD not in html, f"{rota}: HTML do cadastro saiu sem escapar"


def test_painel_escapa_nomes_e_mostra_a_versao_escapada(mundo):
    from apps.instituicoes.models import Escola

    for n, e in enumerate(Escola.objects.filter(rede=mundo.rede_a)):
        Escola.objects.filter(pk=e.pk).update(nome=f"E{n}" + PAYLOAD)
    html = logar(Client(), mundo.u.admin_a).get(reverse("portal:painel")).content.decode()
    assert PAYLOAD not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html


@pytest.mark.parametrize("rota", PORTAL_COM_OBJETO)
def test_paginas_sem_script_nem_manipulador_inline_e_com_csp(rota, mundo):
    usuario = _dono_da_pagina(mundo, rota)
    r = logar(Client(), usuario).get(_url(mundo, rota))
    assert r.status_code == 200
    html = r.content.decode()
    assert not re.search(r"<script(?![^>]*\bsrc=)", html), f"{rota}: script inline"
    assert not re.search(r"<[a-z][^>]*\son[a-z]+\s*=", html, re.I), f"{rota}: manipulador inline"
    assert not re.search(r"href=[\"']javascript:", html, re.I), f"{rota}: link javascript:"
    csp = r.headers.get("Content-Security-Policy", "")
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp, csp
    assert r.headers.get("X-Frame-Options") == "DENY" or "frame-ancestors 'none'" in csp


@pytest.mark.parametrize("rota", PORTAL_COM_OBJETO)
def test_paginas_autenticadas_nao_sao_guardadas_em_cache_compartilhado(rota, mundo):
    usuario = _dono_da_pagina(mundo, rota)
    r = logar(Client(), usuario).get(_url(mundo, rota))
    cc = r.headers.get("Cache-Control", "")
    assert "public" not in cc, f"{rota}: {cc}"


def test_sessao_antiga_nao_vale_depois_do_logout(mundo):
    cliente = logar(Client(), mundo.u.admin_a)
    cookie = cliente.cookies["sessionid"].value
    assert cliente.get(reverse("portal:painel")).status_code == 200
    assert cliente.post(reverse("identidade:sair")).status_code == 302
    roubado = Client()
    roubado.cookies["sessionid"] = cookie
    r = roubado.get(reverse("portal:painel"))
    assert r.status_code == 302 and "/entrar/" in r["Location"]


def test_sessao_expirada_pede_novo_login(mundo, settings):
    from django.contrib.sessions.models import Session

    cliente = logar(Client(), mundo.u.admin_a)
    Session.objects.update(expire_date=timezone.now() - timedelta(seconds=1))
    r = cliente.get(reverse("portal:painel"))
    assert r.status_code == 302 and "/entrar/" in r["Location"]


def test_sessao_sem_segundo_fator_nao_acessa_o_portal(mundo):
    cliente = logar(Client(), mundo.u.admin_a, mfa=False)
    r = cliente.get(reverse("portal:painel"))
    assert r.status_code == 302 and "/entrar/" not in r["Location"] or r.status_code == 403


def test_cookies_de_sessao_e_csrf_tem_flags_seguras():
    from django.conf import settings

    assert settings.SESSION_COOKIE_HTTPONLY is True
    assert settings.SESSION_COOKIE_SAMESITE in ("Lax", "Strict")
    assert settings.CSRF_COOKIE_SAMESITE in ("Lax", "Strict")
    assert settings.SESSION_COOKIE_AGE <= 8 * 3600
