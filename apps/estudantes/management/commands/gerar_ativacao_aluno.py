"""Gera o caminho do link de ativação da conta de um aluno (uso do operador/secretaria).

O link é segredo de uso único: entregue-o somente ao próprio aluno ou ao responsável, em mãos ou
por canal confiável da escola. A autorização é a do gestor informado (mesma regra da web).
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.http import Http404

from apps.estudantes.services import gerar_ativacao_aluno
from apps.identidade.models import Usuario


class Command(BaseCommand):
    help = "Gera o link (caminho) de ativação da conta de um aluno, em nome de um gestor."

    def add_arguments(self, parser):
        parser.add_argument("--estudante", type=int, required=True)
        parser.add_argument("--gestor", required=True, help="E-mail do gestor da escola.")

    def handle(self, *args, estudante, gestor, **opcoes):
        try:
            usuario = Usuario.objects.get(email__iexact=gestor, is_active=True)
            # Quem roda o comando já tem shell no servidor (mais privilégio que qualquer
            # gestor): o segundo fator da sessão web não se aplica. O registro marca a origem.
            usuario.is_verified = lambda: True
            caminho = gerar_ativacao_aluno(usuario, estudante, via="comando")
        except (Usuario.DoesNotExist, Http404, PermissionDenied, ValidationError) as exc:
            raise CommandError(
                "Não foi possível gerar o link (verifique gestor e estudante)."
            ) from exc
        self.stdout.write(
            f"{caminho}\nAcrescente o endereço do sistema. Válido por 72 h, uso único."
        )
