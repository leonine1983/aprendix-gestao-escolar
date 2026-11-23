import pytest
from django.contrib.auth import authenticate
from django.db import IntegrityError, transaction

from apps.identidade.models import Usuario

pytestmark = pytest.mark.django_db

SENHA = "senha-gerada-so-para-teste-0002"


def test_email_e_gravado_em_minusculas():
    usuario = Usuario.objects.create_user(email="  Maria.Teste@Exemplo.INVALID ")
    assert usuario.email == "maria.teste@exemplo.invalid"


def test_email_unico_sem_diferenciar_maiusculas():
    Usuario.objects.create_user(email="dupla@exemplo.invalid")
    with pytest.raises(IntegrityError), transaction.atomic():
        Usuario.objects.create_user(email="DUPLA@exemplo.invalid")


def test_constraint_do_banco_barra_duplicata_que_ignora_save():
    """A restrição case-insensitive vale mesmo para escrita que não passa por save()."""
    Usuario.objects.create_user(email="raiz@exemplo.invalid")
    with pytest.raises(IntegrityError), transaction.atomic():
        Usuario.objects.bulk_create([Usuario(email="RAIZ@exemplo.invalid", password="!")])


def test_login_sem_diferenciar_maiusculas():
    Usuario.objects.create_user(email="login@exemplo.invalid", password=SENHA)
    assert authenticate(username="LOGIN@Exemplo.Invalid", password=SENHA) is not None
    assert authenticate(username="login@exemplo.invalid", password="outra-senha-errada") is None


def test_senha_nunca_fica_em_texto_puro():
    usuario = Usuario.objects.create_user(email="hash@exemplo.invalid", password=SENHA)
    usuario.refresh_from_db()
    assert usuario.password != SENHA
    assert SENHA not in usuario.password
    assert usuario.check_password(SENHA)


def test_usuario_sem_senha_nao_consegue_autenticar():
    usuario = Usuario.objects.create_user(email="semsenha@exemplo.invalid")
    assert usuario.has_usable_password() is False
    assert authenticate(username="semsenha@exemplo.invalid", password="") is None


def test_email_obrigatorio():
    with pytest.raises(ValueError):
        Usuario.objects.create_user(email="")


def test_superusuario_exige_senha():
    with pytest.raises(ValueError):
        Usuario.objects.create_superuser(email="su@exemplo.invalid", password=None)
