from django_otp.plugins.otp_totp.models import TOTPDevice


def dispositivo_de(usuario):
    dispositivo = TOTPDevice.objects.filter(user=usuario, confirmed=True).first()
    if dispositivo is None:
        dispositivo = TOTPDevice.objects.create(user=usuario, name="teste", confirmed=True)
    return dispositivo


def logar(client, usuario, mfa=True):
    """Login de teste. Com `mfa=True` a sessão já passou pelo segundo fator."""
    client.force_login(usuario)
    if mfa:
        sessao = client.session
        sessao["otp_device_id"] = dispositivo_de(usuario).persistent_id
        sessao.save()
    return client


def verificar(*usuarios):
    """Para testes de serviço (sem requisição): simula sessão com MFA verificado."""
    for usuario in usuarios:
        usuario.is_verified = lambda: True
    return usuarios[0] if len(usuarios) == 1 else usuarios


def token_para(usuario, escopo="professor"):
    """Token OAuth válido por 15 min, criado direto (o fluxo completo é testado à parte)."""
    import secrets
    from datetime import timedelta

    from django.utils import timezone
    from oauth2_provider.models import get_access_token_model, get_application_model

    app, _ = get_application_model().objects.get_or_create(
        name="App Teste",
        defaults={
            "client_type": "public",
            "authorization_grant_type": "authorization-code",
            "redirect_uris": "aprendix://oauth/retorno",
            "hash_client_secret": False,
        },
    )
    valor = secrets.token_urlsafe(32)
    get_access_token_model().objects.create(
        user=usuario,
        application=app,
        token=valor,
        expires=timezone.now() + timedelta(minutes=15),
        scope=escopo,
    )
    return valor
