"""Página inicial pública: conteúdo, segurança de página estática e contraste (WCAG 2.2 AA)."""

import re
from pathlib import Path

import pytest
from django.test import Client
from django.urls import reverse

from tests.helpers import logar
from tests.test_portal_contraste import contraste

CSS = Path(__file__).resolve().parent.parent / "apps/portal/static/portal/inicio.css"


def test_anonimo_ve_a_pagina_com_link_para_entrar():
    r = Client().get("/")
    html = r.content.decode()
    assert r.status_code == 200 and reverse("portal:inicio") == "/"
    assert reverse("identidade:entrar") in html
    assert "<h1" in html and html.count("<h1") == 1
    assert 'lang="pt-br"' in html


def test_pagina_nao_tem_script_nem_estilo_inline_nem_recurso_externo():
    html = Client().get("/").content.decode()
    assert "<script" not in html and "style=" not in html and "<style" not in html
    assert not re.search(r'(src|href)="https?://', html)
    assert not re.search(r"\son[a-z]+=", html)


def test_cabecalhos_de_seguranca_e_sem_cache_publico():
    r = Client().get("/")
    assert "script-src" in r["Content-Security-Policy"]
    assert "unsafe-inline" not in r["Content-Security-Policy"].split("script-src")[1].split(";")[0]
    assert "public" not in r.get("Cache-Control", "")


def test_so_aceita_get():
    c = Client()
    assert c.post("/").status_code == 405
    assert c.put("/").status_code == 405


def test_quem_ja_entrou_vai_para_o_painel(db):
    from apps.identidade.models import Usuario
    from tests.test_matriculas import esc  # noqa: F401  (garante o módulo carregado)

    u = Usuario.objects.create_user(email="logado.inicio@exemplo.invalid", password="x" * 14)
    r = logar(Client(), u).get("/")
    assert r.status_code == 302 and r["Location"] == reverse("portal:painel")


def test_pagina_nao_afirma_o_que_nao_existe():
    html = Client().get("/").content.decode().lower()
    for proibido in ("pronto para produção", "certificad", "depoimento", "garantimos", "100%"):
        assert proibido not in html


def _tokens(bloco):
    return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", bloco))


def _temas():
    css = CSS.read_text()
    claro = css[css.index(":root") : css.index("@media")]
    escuro = css[css.index("@media") : css.index("@media (min-width")]
    base = _tokens(claro)
    return {"claro": base, "escuro": {**base, **_tokens(escuro)}}


TEXTOS = [
    ("grafite", "papel"),
    ("grafite", "superficie"),
    ("suave", "papel"),
    ("suave", "superficie"),
    ("tinta", "papel"),
    ("botao-texto", "botao"),
    ("presente", "superficie"),
    ("falta", "superficie"),
]


@pytest.mark.parametrize("tema", ["claro", "escuro"])
@pytest.mark.parametrize(("frente", "fundo"), TEXTOS)
def test_texto_da_pagina_inicial_tem_contraste_minimo_4_5(tema, frente, fundo):
    t = _temas()[tema]
    assert contraste(t[frente], t[fundo]) >= 4.5, (frente, fundo)


def test_animacao_so_roda_sem_preferencia_por_menos_movimento():
    css = CSS.read_text()
    assert "prefers-reduced-motion: no-preference" in css
    fora = css.split("@media (prefers-reduced-motion: no-preference)")[0]
    assert "animation:" not in fora
