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
