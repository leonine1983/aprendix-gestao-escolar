"""Dados fictícios de demonstração: contagens, reprodutibilidade, cenários e proteções."""

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction

from apps.avaliacao.models import Nota
from apps.estrutura_academica.demo import DemoJaExiste, semear
from apps.estudantes.models import Estudante
from apps.frequencia.models import Frequencia
from apps.identidade.models import Usuario
from apps.instituicoes.models import Papel, Rede, Vinculo
from apps.matriculas.models import Matricula, Situacao

pytestmark = pytest.mark.django_db
PEQUENO = dict(escolas=2, turmas=3, estudantes=5, aulas=3, ano=2026)


def test_contagens_e_cenarios():
    r = semear(**PEQUENO)
    t = r["totais"]
    assert (t["escolas"], t["turmas"], t["estudantes"], t["matriculas"]) == (2, 6, 30, 30)
    assert Matricula.objects.filter(situacao=Situacao.TRANSFERIDA).count() == 2  # 1 por escola
    assert Frequencia.objects.count() == t["frequencias"] > 0
    # a última turma de cada escola ainda não tem notas
    assert Nota.objects.filter(turma_disciplina__turma__nome__startswith="3").count() == 0
    assert Nota.objects.count() == t["notas"] > 0
    # professor em mais de uma escola
    compartilhados = [
        u for u in Usuario.objects.all()
        if Vinculo.objects.filter(usuario=u, papel=Papel.PROFESSOR).count() == 2
    ]  # fmt: skip
    assert len(compartilhados) == 1


def test_tudo_e_claramente_ficticio_e_sem_senha_por_padrao():
    r = semear(**PEQUENO)
    assert all(e.endswith("@exemplo.invalid") for e in r["acessos"].values())
    assert all(
        n.startswith("Estudante Demo")
        for n in Estudante.objects.values_list("nome_completo", flat=True)
    )
    assert not any(u.has_usable_password() for u in Usuario.objects.all())


def _foto():
    return (
        list(Nota.objects.order_by("pk").values_list("valor", flat=True)),
        list(Frequencia.objects.order_by("pk").values_list("situacao", flat=True)),
    )


def test_reproduzivel_com_a_mesma_semente_e_muda_com_outra():
    fotos = []
    for semente in (7, 7, 8):
        with transaction.atomic():
            semear(semente=semente, **PEQUENO)
            fotos.append(_foto())
            transaction.set_rollback(True)  # desfaz, para repetir do zero
    assert fotos[0] == fotos[1] and fotos[0] != fotos[2]
    assert not Rede.objects.exists()


def test_nao_sobrescreve_rede_existente_nem_aceita_quantidade_invalida():
    semear(**PEQUENO)
    antes = Estudante.objects.count()
    with pytest.raises(DemoJaExiste):
        semear(**PEQUENO)
    with pytest.raises(ValueError):
        semear(nome_rede="Outra", escolas=0, turmas=1, estudantes=1, aulas=1)
    assert Estudante.objects.count() == antes and Rede.objects.count() == 1


def test_comando_exige_debug_e_so_define_senha_quando_pedida(settings, capsys):
    settings.DEBUG = False
    with pytest.raises(CommandError, match="DEBUG"):
        call_command("semear_demo", "--escolas", "1", "--turmas", "1", "--estudantes", "2")
    assert not Rede.objects.exists()
    settings.DEBUG = True
    call_command(
        "semear_demo", "--escolas", "1", "--turmas", "1", "--estudantes", "2", "--aulas", "1",
        "--senha", "senha-local-de-teste-123",
    )  # fmt: skip
    saida = capsys.readouterr().out
    assert "Rede criada" in saida and "@exemplo.invalid" in saida
    assert "senha-local-de-teste-123" not in saida  # a senha nunca é impressa
    assert Usuario.objects.first().has_usable_password()
    with pytest.raises(CommandError, match="Já existe"):
        call_command("semear_demo", "--escolas", "1", "--turmas", "1", "--estudantes", "2")
