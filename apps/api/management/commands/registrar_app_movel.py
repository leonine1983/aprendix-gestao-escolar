"""Cadastra um aplicativo móvel (cliente OAuth público). Não há tela para isso de propósito."""

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from oauth2_provider.models import get_application_model


class Command(BaseCommand):
    help = "Registra um cliente OAuth público (PKCE) para um aplicativo móvel."

    def add_arguments(self, parser):
        parser.add_argument("--nome", required=True)
        parser.add_argument(
            "--redirect-uri",
            required=True,
            action="append",
            help="URI de retorno exata (https://... ou aprendix://...). Pode repetir.",
        )

    def handle(self, *args, nome, redirect_uri, **opcoes):
        if any("*" in uri for uri in redirect_uri):
            raise CommandError("URI de retorno não pode ter curinga (*).")
        Application = get_application_model()
        app = Application(
            name=nome,
            client_type=Application.CLIENT_PUBLIC,
            authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
            redirect_uris=" ".join(redirect_uri),
            skip_authorization=False,
            hash_client_secret=False,
        )
        try:
            app.full_clean()
        except ValidationError as erro:
            raise CommandError("; ".join(erro.messages)) from erro
        app.save()
        self.stdout.write(f"client_id: {app.client_id}")
