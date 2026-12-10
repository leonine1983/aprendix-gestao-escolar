"""MFA (TOTP): exigência por perfil, configuração, verificação, abuso e admin."""

import re

import pytest
from django.urls import reverse
from django_otp.oath import TOTP
from django_otp.plugins.otp_static.models import StaticDevice
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.auditoria.models import RegistroAuditoria
from apps.identidade import mfa
from apps.identidade.models import Usuario
from apps.instituicoes.models import Papel, Vinculo
from tests.helpers import logar

pytestmark = pytest.mark.django_db
SENHA = "uma-senha-longa-e-unica-123"


def codigo_atual(dispositivo, deslocamento=0):
    totp = TOTP(dispositivo.bin_key, dispositivo.step, dispositivo.t0, dispositivo.digits)
    totp.time = totp.time + deslocamento * dispositivo.step
    return str(totp.token()).zfill(dispositivo.digits)


@pytest.fixture
def su(cenario):
    return cenario.u.superuser


# --- Quem precisa de MFA ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("usuario", "exige"),
    [
        ("superuser", True),
        ("admin_a", True),
        ("gestor_a1", True),
        ("prof_a1", False),
        ("sem_vinculo", False),
    ],
)
def test_exigencia_por_perfil(cenario, usuario, exige):
    assert mfa.exige_mfa(getattr(cenario.u, usuario)) is exige


def test_staff_exige_mfa(cenario):
    staff = Usuario.objects.create_user(email="staff@exemplo.invalid", is_staff=True)
    assert mfa.exige_mfa(staff)


def test_usuario_inativo_ou_anonimo_nao_exige(cenario):
    from django.contrib.auth.models import AnonymousUser

    cenario.u.superuser.is_active = False
    assert not mfa.exige_mfa(cenario.u.superuser)
    assert not mfa.exige_mfa(AnonymousUser())


def test_vinculo_administrativo_vencido_nao_exige(cenario):
    from datetime import timedelta

    v = Vinculo.objects.get(usuario=cenario.u.gestor_a1)
    v.inicio = cenario.hoje - timedelta(days=30)
    v.fim = cenario.hoje - timedelta(days=1)
    v.save()
    assert not mfa.exige_mfa(cenario.u.gestor_a1)


def test_verificado_falha_fechado_sem_atributo(cenario):
    assert mfa.verificado(cenario.u.superuser) is False


# --- Sem MFA verificado não há acesso --------------------------------------------------------


@pytest.mark.parametrize("usuario", ["superuser", "admin_a", "gestor_a1"])
def test_sem_mfa_verificado_api_responde_403(client, cenario, usuario):
    logar(client, getattr(cenario.u, usuario), mfa=False)
    resposta = client.get(reverse("instituicoes:lista"))
    assert resposta.status_code == 403
    assert resposta.json() == {"erro": "mfa_necessario"}
    resposta = client.get(reverse("instituicoes:detalhe", args=[cenario.a1.pk]))
    assert resposta.status_code == 403


def test_sem_mfa_nao_consegue_renomear(client, cenario):
    logar(client, cenario.u.gestor_a1, mfa=False)
    resposta = client.post(
        reverse("instituicoes:renomear", args=[cenario.a1.pk]),
        data='{"nome": "Invasora"}',
        content_type="application/json",
    )
    assert resposta.status_code == 403
    cenario.a1.refresh_from_db()
    assert cenario.a1.nome != "Invasora"
    assert not RegistroAuditoria.objects.filter(acao="escola.renomeada").exists()


def test_professor_nao_precisa_de_mfa(client, cenario):
    logar(client, cenario.u.prof_a1, mfa=False)
    assert client.get(reverse("instituicoes:lista")).status_code == 200


# --- Login encaminha ao MFA ------------------------------------------------------------------


def _entrar(client, usuario, senha=SENHA, next_=""):
    return client.post(
        reverse("identidade:entrar"),
        {"username": usuario.email, "password": senha, "next": next_},
    )


@pytest.fixture
def com_senha(cenario):
    for u in cenario.u.__dict__.values():
        u.set_password(SENHA)
        u.save()


def test_login_de_administrador_vai_para_configurar_mfa(client, cenario, com_senha):
    resposta = _entrar(client, cenario.u.gestor_a1)
    assert resposta.status_code == 302
    assert resposta["Location"].startswith(reverse("identidade:mfa"))
    seguinte = client.get(resposta["Location"])
    assert seguinte["Location"].startswith(reverse("identidade:mfa_configurar"))


def test_login_com_dispositivo_vai_para_verificar(client, cenario, com_senha):
    TOTPDevice.objects.create(user=cenario.u.gestor_a1, name="x", confirmed=True)
    resposta = _entrar(client, cenario.u.gestor_a1)
    seguinte = client.get(resposta["Location"])
    assert seguinte["Location"].startswith(reverse("identidade:mfa_verificar"))


def test_login_de_professor_sem_dispositivo_nao_passa_pelo_mfa(client, cenario, com_senha):
    resposta = _entrar(client, cenario.u.prof_a1)
    assert resposta["Location"] == "/painel/"


def test_autenticado_sem_mfa_visitando_entrar_e_levado_ao_mfa(client, cenario):
    logar(client, cenario.u.gestor_a1, mfa=False)
    resposta = client.get(reverse("identidade:entrar"))
    assert resposta.status_code == 302
    assert resposta["Location"].startswith(reverse("identidade:mfa"))


# --- Configuração ----------------------------------------------------------------------------


def test_configurar_mostra_qr_e_chave(client, cenario):
    logar(client, cenario.u.gestor_a1, mfa=False)
    resposta = client.get(reverse("identidade:mfa_configurar"))
    assert resposta.status_code == 200
    corpo = resposta.content.decode()
    assert "<svg" in corpo
    assert re.search(r"<code>[A-Z2-7]{32}</code>", corpo)
    assert "no-store" in resposta["Cache-Control"]


def test_qr_nao_leva_dado_do_usuario_para_o_html(client, cenario):
    """O SVG do QR entra com `mark_safe`: nada controlado pelo usuário pode ir dentro dele."""
    hostil = "<img src=x onerror=alert(1)>\"'&"
    Usuario.objects.filter(pk=cenario.u.gestor_a1.pk).update(email="x@exemplo.invalid", nome=hostil)
    logar(client, cenario.u.gestor_a1, mfa=False)
    corpo = client.get(reverse("identidade:mfa_configurar")).content.decode()
    svg = corpo[corpo.index("<svg") : corpo.index("</svg>") + 6]
    assert "onerror" not in svg and "<img" not in svg and "alert" not in svg
    assert "onerror" not in corpo and "<img src=x" not in corpo
    assert svg.count("<script") == 0 and "javascript:" not in svg


def test_configurar_exige_login(client):
    resposta = client.get(reverse("identidade:mfa_configurar"))
    assert resposta.status_code == 302
    assert reverse("identidade:entrar") in resposta["Location"]


def test_recarregar_configurar_mantem_a_mesma_chave(client, cenario):
    logar(client, cenario.u.gestor_a1, mfa=False)
    a = client.get(reverse("identidade:mfa_configurar")).content.decode()
    b = client.get(reverse("identidade:mfa_configurar")).content.decode()
    pega = lambda t: re.search(r"<code>([A-Z2-7]{32})</code>", t).group(1)  # noqa: E731
    assert pega(a) == pega(b)
    assert TOTPDevice.objects.filter(user=cenario.u.gestor_a1).count() == 1


def test_configuracao_completa_verifica_sessao_e_gera_codigos(client, cenario):
    usuario = cenario.u.gestor_a1
    logar(client, usuario, mfa=False)
    client.get(reverse("identidade:mfa_configurar"))
    dispositivo = TOTPDevice.objects.get(user=usuario)
    assert not dispositivo.confirmed
    resposta = client.post(
        reverse("identidade:mfa_configurar"), {"codigo": codigo_atual(dispositivo)}
    )
    assert resposta.status_code == 200
    codigos = re.findall(r"<code>([a-z0-9]{8})</code>", resposta.content.decode())
    assert len(codigos) == 10
    assert len(set(codigos)) == 10
    dispositivo.refresh_from_db()
    assert dispositivo.confirmed
    assert client.get(reverse("instituicoes:lista")).status_code == 200
    assert RegistroAuditoria.objects.filter(acao="mfa.configurado").count() == 1


def test_codigo_errado_na_configuracao_nao_confirma(client, cenario):
    usuario = cenario.u.gestor_a1
    logar(client, usuario, mfa=False)
    client.get(reverse("identidade:mfa_configurar"))
    resposta = client.post(reverse("identidade:mfa_configurar"), {"codigo": "000000"})
    assert resposta.status_code == 400
    assert not TOTPDevice.objects.get(user=usuario).confirmed
    assert client.get(reverse("instituicoes:lista")).status_code == 403


def test_nao_cadastra_segundo_dispositivo_sem_verificar(client, cenario):
    """Só a senha roubada não basta para trocar o autenticador."""
    usuario = cenario.u.gestor_a1
    TOTPDevice.objects.create(user=usuario, name="dono", confirmed=True)
    logar(client, usuario, mfa=False)
    resposta = client.get(reverse("identidade:mfa_configurar"))
    assert resposta.status_code == 302
    assert "verificar" in client.get(resposta["Location"])["Location"]
    resposta = client.post(reverse("identidade:mfa_configurar"), {"codigo": "123456"})
    assert resposta.status_code == 302
    assert TOTPDevice.objects.filter(user=usuario).count() == 1


# --- Verificação -----------------------------------------------------------------------------


@pytest.fixture
def adm(client, cenario):
    usuario = cenario.u.gestor_a1
    dispositivo = TOTPDevice.objects.create(user=usuario, name="d", confirmed=True)
    logar(client, usuario, mfa=False)
    return usuario, dispositivo


def test_verificar_com_codigo_correto_libera_acesso(client, cenario, adm):
    _, dispositivo = adm
    resposta = client.post(
        reverse("identidade:mfa_verificar"), {"codigo": codigo_atual(dispositivo)}
    )
    assert resposta.status_code == 302
    assert client.get(reverse("instituicoes:lista")).status_code == 200
    assert RegistroAuditoria.objects.filter(acao="mfa.verificado").count() == 1


def test_codigo_errado_nao_libera_e_e_auditado(client, cenario, adm):
    resposta = client.post(reverse("identidade:mfa_verificar"), {"codigo": "000000"})
    assert resposta.status_code == 400
    assert client.get(reverse("instituicoes:lista")).status_code == 403
    assert RegistroAuditoria.objects.filter(acao="mfa.falhou").count() == 1


@pytest.mark.parametrize("codigo", ["", "   ", "abc", "1" * 500, "' OR 1=1 --"])
def test_entradas_hostis_no_codigo(client, cenario, adm, codigo):
    resposta = client.post(reverse("identidade:mfa_verificar"), {"codigo": codigo})
    assert resposta.status_code == 400


def test_codigo_ausente_no_post(client, cenario, adm):
    assert client.post(reverse("identidade:mfa_verificar"), {}).status_code == 400


def test_forca_bruta_e_limitada_pelo_django_otp(client, cenario, adm):
    """Após falhas seguidas o dispositivo se bloqueia: nem o código certo vale por um tempo."""
    _, dispositivo = adm
    for _ in range(5):
        client.post(reverse("identidade:mfa_verificar"), {"codigo": "000000"})
    resposta = client.post(
        reverse("identidade:mfa_verificar"), {"codigo": codigo_atual(dispositivo)}
    )
    assert resposta.status_code == 400
    assert client.get(reverse("instituicoes:lista")).status_code == 403


def test_codigo_nao_pode_ser_reutilizado(client, cenario, adm):
    _, dispositivo = adm
    codigo = codigo_atual(dispositivo)
    assert client.post(reverse("identidade:mfa_verificar"), {"codigo": codigo}).status_code == 302
    # Outra sessão do mesmo usuário tenta o mesmo código (replay).
    from django.test import Client

    outro = logar(Client(), cenario.u.gestor_a1, mfa=False)
    dispositivo.refresh_from_db()
    resposta = outro.post(reverse("identidade:mfa_verificar"), {"codigo": codigo})
    assert resposta.status_code == 400


def test_codigo_de_recuperacao_vale_uma_vez(client, cenario, adm):
    usuario, _ = adm
    estatico = StaticDevice.objects.create(user=usuario, name="r", confirmed=True)
    estatico.token_set.create(token="abcd1234")
    assert (
        client.post(reverse("identidade:mfa_verificar"), {"codigo": "abcd1234"}).status_code == 302
    )
    assert client.get(reverse("instituicoes:lista")).status_code == 200
    assert RegistroAuditoria.objects.filter(acao="mfa.recuperacao_usada").count() == 1
    from django.test import Client

    outro = logar(Client(), usuario, mfa=False)
    assert (
        outro.post(reverse("identidade:mfa_verificar"), {"codigo": "abcd1234"}).status_code == 400
    )


def test_dispositivo_de_outro_usuario_na_sessao_nao_verifica(client, cenario):
    """Colocar o id do dispositivo de outra pessoa na sessão não vale como verificação."""
    alheio = TOTPDevice.objects.create(user=cenario.u.gestor_b1, name="b", confirmed=True)
    logar(client, cenario.u.gestor_a1, mfa=False)
    sessao = client.session
    sessao["otp_device_id"] = alheio.persistent_id
    sessao.save()
    assert client.get(reverse("instituicoes:lista")).status_code == 403


def test_verificar_sem_login_redireciona(client):
    assert client.post(reverse("identidade:mfa_verificar"), {"codigo": "1"}).status_code == 302


def test_csrf_exigido_na_verificacao(cenario):
    from django.test import Client

    usuario = cenario.u.gestor_a1
    TOTPDevice.objects.create(user=usuario, name="d", confirmed=True)
    c = Client(enforce_csrf_checks=True)
    logar(c, usuario, mfa=False)
    assert c.post(reverse("identidade:mfa_verificar"), {"codigo": "123456"}).status_code == 403


def test_paginas_de_mfa_nao_sao_cacheadas(client, cenario, adm):
    resposta = client.get(reverse("identidade:mfa_verificar"))
    assert "no-store" in resposta["Cache-Control"]


@pytest.mark.parametrize(
    "alvo", ["https://evil.example/", "//evil.example/", "javascript:alert(1)"]
)
def test_next_externo_e_ignorado(client, cenario, adm, alvo):
    _, dispositivo = adm
    url = f"{reverse('identidade:mfa_verificar')}?next={alvo}"
    resposta = client.post(url, {"codigo": codigo_atual(dispositivo), "next": alvo})
    assert resposta["Location"] == "/painel/"


def test_next_interno_e_respeitado(client, cenario, adm):
    _, dispositivo = adm
    resposta = client.post(
        reverse("identidade:mfa_verificar"),
        {"codigo": codigo_atual(dispositivo), "next": "/saude/"},
    )
    assert resposta["Location"] == "/saude/"


def test_segredos_nao_vao_para_a_auditoria(client, cenario, adm):
    usuario, dispositivo = adm
    codigo = codigo_atual(dispositivo)
    client.post(reverse("identidade:mfa_verificar"), {"codigo": "999999"})
    client.post(reverse("identidade:mfa_verificar"), {"codigo": codigo})
    texto = " ".join(
        f"{r.acao} {r.contexto} {r.antes} {r.depois}" for r in RegistroAuditoria.objects.all()
    )
    assert codigo not in texto
    assert "999999" not in texto
    assert dispositivo.key not in texto


# --- Admin do Django -------------------------------------------------------------------------


def _admin(path=""):
    return reverse("admin:index") + path


def test_admin_anonimo_vai_para_login_unico(client):
    resposta = client.get(_admin(), follow=True)
    assert resposta.redirect_chain[-1][0].startswith(reverse("identidade:entrar"))


def test_admin_superusuario_sem_mfa_nao_entra(client, su):
    logar(client, su, mfa=False)
    resposta = client.get(_admin(), follow=False)
    assert resposta.status_code == 302
    seguinte = client.get(resposta["Location"])
    assert seguinte.status_code == 302
    assert seguinte["Location"].startswith(reverse("identidade:mfa"))


def test_admin_superusuario_com_mfa_entra(client, su):
    logar(client, su)
    assert client.get(_admin()).status_code == 200


def test_admin_nao_staff_com_mfa_nao_entra(client, cenario):
    logar(client, cenario.u.prof_a1)
    resposta = client.get(_admin())
    assert resposta.status_code in (302, 403)
    assert resposta.status_code != 200


def test_login_proprio_do_admin_nao_existe(client):
    resposta = client.post(reverse("admin:login"), {"username": "x", "password": "y"})
    assert resposta.status_code == 302
    assert reverse("identidade:entrar") in resposta["Location"]


def test_admin_nao_redireciona_para_fora(client):
    resposta = client.get(reverse("admin:login") + "?next=https://evil.example/")
    assert "evil.example" not in resposta["Location"].replace("%3A", ":").replace("%2F", "/")


def test_papel_helper_e_constantes_existem():
    assert Papel.GESTOR in {Papel.ADMIN_REDE, Papel.GESTOR, Papel.SECRETARIA}


# --- A política falha fechada mesmo sem passar pela view -------------------------------------


@pytest.mark.parametrize("usuario", ["superuser", "admin_a", "gestor_a1"])
def test_politica_nega_tudo_enquanto_mfa_pendente(cenario, usuario):
    u = getattr(cenario.u, usuario)
    from apps.instituicoes import policies

    assert not policies.escolas_acessiveis(u).exists()
    assert policies.papeis_na_escola(u, cenario.a1) == set()
    u.is_verified = lambda: True
    assert policies.escolas_acessiveis(u).exists()


# --- Reset de MFA (comando manual) -----------------------------------------------------------


def test_reset_remove_dispositivos_derruba_sessao_e_audita(client, cenario):
    from django.core.management import call_command

    usuario = cenario.u.gestor_a1
    TOTPDevice.objects.create(user=usuario, name="d", confirmed=True)
    StaticDevice.objects.create(user=usuario, name="r", confirmed=True)
    logar(client, usuario)
    call_command(
        "resetar_mfa", email=usuario.email.upper(), motivo="chamado 1, identidade confirmada"
    )
    assert not TOTPDevice.objects.filter(user=usuario).exists()
    assert not StaticDevice.objects.filter(user=usuario).exists()
    assert client.get(reverse("instituicoes:lista")).status_code == 401
    registro = RegistroAuditoria.objects.get(acao="mfa.resetado")
    assert registro.contexto["dispositivos_removidos"] == 2


def test_reset_exige_motivo_e_usuario_existente(cenario):
    from django.core.management import CommandError, call_command

    with pytest.raises(CommandError):
        call_command("resetar_mfa", email=cenario.u.gestor_a1.email, motivo="curto")
    with pytest.raises(CommandError):
        call_command(
            "resetar_mfa", email="nao@existe.invalid", motivo="motivo suficientemente longo"
        )
    assert not RegistroAuditoria.objects.filter(acao="mfa.resetado").exists()


def test_reset_nao_afeta_outros_usuarios(cenario):
    from django.core.management import call_command

    TOTPDevice.objects.create(user=cenario.u.gestor_a1, name="a", confirmed=True)
    outro = TOTPDevice.objects.create(user=cenario.u.gestor_b1, name="b", confirmed=True)
    call_command(
        "resetar_mfa", email=cenario.u.gestor_a1.email, motivo="motivo suficientemente longo"
    )
    assert TOTPDevice.objects.filter(pk=outro.pk).exists()
