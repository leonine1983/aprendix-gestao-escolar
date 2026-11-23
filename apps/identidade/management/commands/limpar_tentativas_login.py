from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.identidade.models import TentativaLogin


class Command(BaseCommand):
    help = "Apaga tentativas de login antigas (dado operacional, sem valor de auditoria)."

    def add_arguments(self, parser):
        parser.add_argument("--dias", type=int, default=30)

    def handle(self, *args, **opcoes):
        limite = timezone.now() - timedelta(days=opcoes["dias"])
        apagadas, _ = TentativaLogin.objects.filter(criado_em__lt=limite).delete()
        self.stdout.write(f"{apagadas} tentativa(s) apagada(s).")
