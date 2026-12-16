"""Contraste (WCAG 2.2 AA) das cores do design system, nos temas claro e escuro."""

import re
from pathlib import Path

import pytest

CSS = Path(__file__).resolve().parent.parent / "apps/portal/static/portal/aprendix.css"


def _tokens(bloco):
    return dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})", bloco))


def _temas():
    css = CSS.read_text()
    claro = css[css.index(":root") : css.index("@media")]
    escuro = css[css.index("@media") : css.index("* { box-sizing")]
    base = _tokens(claro)
    return {"claro": base, "escuro": {**base, **_tokens(escuro)}}


def _luz(cor):
    canais = [int(cor[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in canais]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contraste(a, b):
    claro, escuro = sorted((_luz(a), _luz(b)), reverse=True)
    return (claro + 0.05) / (escuro + 0.05)


TEXTOS = [
    ("texto", "fundo"),
    ("texto", "superficie"),
    ("suave", "fundo"),
    ("suave", "superficie"),
    ("primaria", "fundo"),
    ("primaria", "superficie"),
    ("primaria-texto", "primaria"),
    ("ok", "superficie"),
    ("alerta", "superficie"),
]
COMPONENTES = [
    ("borda-campo", "superficie"),
    ("borda-campo", "fundo"),
    ("foco", "superficie"),
    ("foco", "fundo"),
    ("margem", "superficie"),
]


@pytest.mark.parametrize("tema", ["claro", "escuro"])
@pytest.mark.parametrize(("frente", "fundo"), TEXTOS)
def test_texto_tem_contraste_minimo_4_5(tema, frente, fundo):
    t = _temas()[tema]
    assert contraste(t[frente], t[fundo]) >= 4.5, (frente, fundo)


@pytest.mark.parametrize("tema", ["claro", "escuro"])
@pytest.mark.parametrize(("frente", "fundo"), COMPONENTES)
def test_borda_de_campo_tem_contraste_minimo_3(tema, frente, fundo):
    t = _temas()[tema]
    assert contraste(t[frente], t[fundo]) >= 3.0, (frente, fundo)


def test_campos_e_botoes_usam_a_borda_de_campo():
    css = CSS.read_text()
    for seletor in ("input[type=text]", "textarea {", "button, .primario"):
        i = css.index(seletor)
        assert "var(--borda-campo)" in css[i : css.index("}", i)], seletor


TEMPLATES = CSS.parent.parent.parent / "templates/portal"


@pytest.mark.parametrize("arquivo", sorted(p.name for p in TEMPLATES.glob("*.html")))
def test_toda_tabela_fica_num_conteiner_de_rolagem(arquivo):
    """Reflow (WCAG 1.4.10): tabela larga rola dentro do contêiner, não a página inteira."""
    html = (TEMPLATES / arquivo).read_text()
    assert html.count("<table") == html.count('class="rolagem"'), arquivo
    assert "tabela-rolavel" not in html, arquivo  # classe que não existe no CSS


def test_css_do_conteiner_de_rolagem_e_da_grade_de_cartoes():
    css = CSS.read_text()
    assert ".rolagem { overflow-x: auto; position: relative; }" in css  # prende o texto oculto
    assert "minmax(min(15rem, 100%), 1fr)" in css  # coluna nunca maior que a tela
