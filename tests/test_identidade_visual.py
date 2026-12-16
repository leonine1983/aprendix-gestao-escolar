"""Visual das telas de identidade: mesmos tokens do portal, contraste AA nos dois temas, sem estilo inline."""

import re
from pathlib import Path

import pytest
from django.urls import reverse

from tests.test_portal_contraste import CSS as CSS_PORTAL
from tests.test_portal_contraste import contraste

CSS_ENTRAR = Path(__file__).resolve().parent.parent / "apps/identidade/static/identidade/entrar.css"
TOKENS_COMPARTILHADOS = (
    "fundo",
    "superficie",
    "texto",
    "suave",
    "primaria",
    "primaria-texto",
    "borda",
    "borda-campo",
    "alerta",
    "margem",
    "pauta",
    "foco",
)


def _tokens(bloco):
    return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", bloco))


def _temas(arquivo):
    css = arquivo.read_text()
    claro = css[css.index(":root") : css.index("@media")]
    escuro = css[css.index("@media") : css.index("* { box-sizing")]
    base = _tokens(claro)
    return {"claro": base, "escuro": {**base, **_tokens(escuro)}}


@pytest.mark.parametrize("tema", ["claro", "escuro"])
def test_login_usa_os_mesmos_tokens_do_portal(tema):
    portal, entrar = _temas(CSS_PORTAL)[tema], _temas(CSS_ENTRAR)[tema]
    for nome in TOKENS_COMPARTILHADOS:
        assert entrar[nome] == portal[nome], (tema, nome)


@pytest.mark.parametrize("tema", ["claro", "escuro"])
@pytest.mark.parametrize(
    ("frente", "fundo", "minimo"),
    [
        ("texto", "fundo", 4.5),
        ("texto", "superficie", 4.5),
        ("suave", "superficie", 4.5),
        ("primaria", "superficie", 4.5),
        ("primaria-texto", "primaria", 4.5),
        ("alerta", "superficie", 4.5),
        ("borda-campo", "superficie", 3.0),
        ("foco", "superficie", 3.0),
        ("margem", "superficie", 3.0),
    ],
)
def test_login_tem_contraste_minimo(tema, frente, fundo, minimo):
    t = _temas(CSS_ENTRAR)[tema]
    assert contraste(t[frente], t[fundo]) >= minimo, (tema, frente, fundo)


def test_movimento_so_sem_preferencia_por_reducao():
    css = CSS_ENTRAR.read_text()
    assert css.count("animation:") == 1
    assert css.index("animation:") > css.index("prefers-reduced-motion: no-preference")


def test_login_sem_estilo_ou_script_inline(client):
    html = client.get(reverse("identidade:entrar")).content.decode()
    assert "<script" not in html and "<style" not in html and " style=" not in html
    assert f'href="{reverse("portal:inicio")}"' in html  # marca leva à página inicial
