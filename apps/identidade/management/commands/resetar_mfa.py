"""Remove os dispositivos de MFA de um usuário (perda de celular e de códigos).

Operação de suporte, feita só por quem tem acesso ao servidor. Exige motivo e é auditada.
As sessões abertas e os tokens de aplicativos (OAuth) do usuário são encerrados;
no próximo login ele cadastra um novo autenticador.
"""

from django.contrib.auth import SESSION_KEY
from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from django_otp.plugins.otp_static.models import StaticDevice
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.auditoria.services import registrar
from apps.identidade.models import Usuario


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
            removidos = TOTPDevice.objects.filter(user=usuario).delete()[0]
            removidos += StaticDevice.objects.filter(user=usuario).delete()[0]
            sessoes = self._encerrar_sessoes(usuario)
            credenciais = self._revogar_tokens(usuario)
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

    @staticmethod
    def _encerrar_sessoes(usuario):
        """Apaga as sessões do usuário (só sessões do mesmo backend de banco de dados)."""
        alvo = str(usuario.pk)
        ids = [
            s.pk
            for s in Session.objects.all().iterator()
            if s.get_decoded().get(SESSION_KEY) == alvo
        ]
        Session.objects.filter(pk__in=ids).delete()
        return len(ids)

    @staticmethod
    def _revogar_tokens(usuario):
        """Revoga tokens de acesso e de renovação dos aplicativos (celular perdido)."""
        from oauth2_provider.models import get_access_token_model, get_refresh_token_model

        agora = timezone.now()
        acessos = get_access_token_model().objects.filter(user=usuario)
        renovacoes = get_refresh_token_model().objects.filter(user=usuario, revoked__isnull=True)
        total = renovacoes.update(revoked=agora)
        total += acessos.count()
        acessos.delete()
        return total
