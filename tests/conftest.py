"""Cenário fictício compartilhado. Nenhum dado real; nenhuma senha utilizável por padrão."""

from types import SimpleNamespace

import pytest
from django.utils import timezone

from apps.identidade.models import Usuario
from apps.instituicoes.models import Escola, Papel, Rede, Vinculo


def novo_usuario(email, **extra):
    return Usuario.objects.create_user(email=email, **extra)


@pytest.fixture
def cenario(db):
    """Duas redes fictícias. Rede A: escolas A1 e A2. Rede B: escola B1."""
    rede_a = Rede.objects.create(nome="Rede Fictícia A")
    rede_b = Rede.objects.create(nome="Rede Fictícia B")
    a1 = Escola.objects.create(rede=rede_a, nome="Escola A1")
    a2 = Escola.objects.create(rede=rede_a, nome="Escola A2")
    b1 = Escola.objects.create(rede=rede_b, nome="Escola B1")

    u = SimpleNamespace(
        admin_a=novo_usuario("admin.a@exemplo.invalid"),
        gestor_a1=novo_usuario("gestor.a1@exemplo.invalid"),
        prof_a1=novo_usuario("prof.a1@exemplo.invalid"),
        gestor_b1=novo_usuario("gestor.b1@exemplo.invalid"),
        sem_vinculo=novo_usuario("sem.vinculo@exemplo.invalid"),
        superuser=Usuario.objects.create_superuser(
            email="root@exemplo.invalid", password="senha-gerada-so-para-teste-0001"
        ),
    )
    Vinculo.objects.create(usuario=u.admin_a, papel=Papel.ADMIN_REDE, rede=rede_a)
    Vinculo.objects.create(usuario=u.gestor_a1, papel=Papel.GESTOR, rede=rede_a, escola=a1)
    Vinculo.objects.create(usuario=u.prof_a1, papel=Papel.PROFESSOR, rede=rede_a, escola=a1)
    Vinculo.objects.create(usuario=u.gestor_b1, papel=Papel.GESTOR, rede=rede_b, escola=b1)

    return SimpleNamespace(
        rede_a=rede_a, rede_b=rede_b, a1=a1, a2=a2, b1=b1, u=u, hoje=timezone.localdate()
    )
