"""Remoção do segundo fator (perda do autenticador), usada pelo suporte e pelo e-mail."""

from django.contrib.auth import SESSION_KEY
from django.contrib.sessions.models import Session
from django.db import transaction
from django.utils import timezone
from django_otp.plugins.otp_email.models import EmailDevice
from django_otp.plugins.otp_static.models import StaticDevice
from django_otp.plugins.otp_totp.models import TOTPDevice


@transaction.atomic
def remover_segundo_fator(usuario, *, manter_sessao=None):
    """Apaga dispositivos, encerra sessões e revoga tokens. Devolve as três contagens."""
    removidos = TOTPDevice.objects.filter(user=usuario).delete()[0]
    removidos += StaticDevice.objects.filter(user=usuario).delete()[0]
    EmailDevice.objects.filter(user=usuario).delete()
    return removidos, _encerrar_sessoes(usuario, manter_sessao), _revogar_tokens(usuario)


def _encerrar_sessoes(usuario, manter):
    """Apaga as sessões do usuário (só sessões do backend de banco de dados)."""
    alvo = str(usuario.pk)
    ids = [
        s.pk
        for s in Session.objects.all().iterator()
        if s.pk != manter and s.get_decoded().get(SESSION_KEY) == alvo
    ]
    Session.objects.filter(pk__in=ids).delete()
    return len(ids)


def _revogar_tokens(usuario):
    """Revoga tokens de acesso e de renovação dos aplicativos (celular perdido)."""
    from oauth2_provider.models import get_access_token_model, get_refresh_token_model

    acessos = get_access_token_model().objects.filter(user=usuario)
    renovacoes = get_refresh_token_model().objects.filter(user=usuario, revoked__isnull=True)
    total = renovacoes.update(revoked=timezone.now())
    total += acessos.count()
    acessos.delete()
    # Pega o que uma renovação concorrente gravou durante a primeira passagem.
    total += renovacoes.update(revoked=timezone.now())
    return total
