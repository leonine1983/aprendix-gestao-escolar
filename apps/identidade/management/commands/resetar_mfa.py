"""Remove os dispositivos de MFA de um usuário (perda de celular e de códigos).

Operação de suporte, feita só por quem tem acesso ao servidor. Exige motivo e é auditada.
As sessões abertas e os tokens de aplicativos (OAuth) do usuário são encerrados;
no próximo login ele cadastra um novo autenticador.
"""

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.auditoria.services import registrar
from apps.identidade.models import Usuario
from apps.identidade.recuperacao import remover_segundo_fator


class Command(BaseCommand):
    help = "Remove os dispositivos de MFA de um usuário, com motivo registrado na auditoria."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument("--motivo", required=True, help="Por que o reset foi autorizado.")

    def handle(self, *args, email, motivo, **opcoes):
        motivo = motivo.strip()
        if len(motivo) < 10:
            raise CommandError("Descreva o motivo com pelo menos 10 caracteres.")
        try:
            usuario = Usuario.objects.get_by_natural_key(email)
        except Usuario.DoesNotExist as exc:
            raise CommandError("Usuário não encontrado.") from exc
        with transaction.atomic():
            removidos, sessoes, credenciais = remover_segundo_fator(usuario)
            registrar(
                "mfa.resetado",
                "Usuario",
                usuario.pk,
                contexto={
                    "motivo": motivo[:300],
                    "dispositivos_removidos": removidos,
                    "sessoes_encerradas": sessoes,
                    "credenciais_de_apps_revogadas": credenciais,
                },
            )
        self.stdout.write(f"MFA de {usuario.email} removido. Novo cadastro no próximo login.")
