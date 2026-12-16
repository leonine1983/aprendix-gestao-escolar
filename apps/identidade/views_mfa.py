"""Configuração e verificação do segundo fator (TOTP + códigos de recuperação)."""

import base64
import logging
from datetime import timedelta

import segno
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.mail import send_mail
from django.db import transaction
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.utils.safestring import mark_safe
from django.views import View
from django.views.decorators.cache import never_cache
from django_otp import login as otp_login
from django_otp import match_token
from django_otp.plugins.otp_email.models import EmailDevice
from django_otp.plugins.otp_static.models import StaticDevice, StaticToken
from django_otp.plugins.otp_totp.models import TOTPDevice

from apps.auditoria.models import RegistroAuditoria
from apps.auditoria.services import registrar

from . import mfa, recuperacao

NOME_DISPOSITIVO = "Aplicativo autenticador"
NOME_RECUPERACAO = "Códigos de recuperação"
NOME_EMAIL = "Recuperação por e-mail"
logger = logging.getLogger(__name__)


def _destino(request):
    """`next` só é aceito se for do próprio site; caso contrário, o destino padrão."""
    candidato = request.POST.get("next") or request.GET.get("next") or ""
    if candidato and url_has_allowed_host_and_scheme(
        candidato, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return candidato
    return settings.LOGIN_REDIRECT_URL


def _com_next(nome, destino):
    return f"{reverse(nome)}?{urlencode({'next': destino})}"


def _email_disponivel(usuario):
    return settings.MFA_EMAIL_ATIVO and mfa.pode_recuperar_por_email(usuario)


def _protegida(classe):
    for decorador in (login_required, never_cache):
        classe.dispatch = method_decorator(decorador)(classe.dispatch)
    return classe


def _confirmado(usuario):
    return TOTPDevice.objects.filter(user=usuario, confirmed=True).first()


@login_required
@never_cache
def roteador(request):
    destino = _destino(request)
    usuario = request.user
    if mfa.verificado(usuario):
        return redirect(destino)
    if mfa.tem_dispositivo(usuario):
        return redirect(_com_next("identidade:mfa_verificar", destino))
    if mfa.exige_mfa(usuario):
        return redirect(_com_next("identidade:mfa_configurar", destino))
    return redirect(destino)


@_protegida
class VerificarView(View):
    template = "identidade/mfa_verificar.html"

    def get(self, request):
        if mfa.verificado(request.user) or not mfa.tem_dispositivo(request.user):
            return redirect(_com_next("identidade:mfa", _destino(request)))
        contexto = {"next": _destino(request), "email_ativo": _email_disponivel(request.user)}
        return render(request, self.template, contexto)

    def post(self, request):
        usuario = request.user
        if not mfa.tem_dispositivo(usuario):
            return redirect(_com_next("identidade:mfa", _destino(request)))
        token = (request.POST.get("codigo") or "").strip().replace(" ", "")[:32]
        dispositivo = match_token(usuario, token) if token else None
        if dispositivo is None:
            registrar("mfa.falhou", "Usuario", usuario.pk, usuario=usuario, request=request)
            contexto = {
                "next": _destino(request),
                "erro": True,
                "email_ativo": _email_disponivel(usuario),
            }
            return render(request, self.template, contexto, status=400)
        otp_login(request, dispositivo)
        recuperacao = isinstance(dispositivo, StaticDevice)
        registrar(
            "mfa.recuperacao_usada" if recuperacao else "mfa.verificado",
            "Usuario",
            usuario.pk,
            usuario=usuario,
            request=request,
        )
        return redirect(_destino(request))


@_protegida
class ConfigurarView(View):
    template = "identidade/mfa_configurar.html"
    template_codigos = "identidade/mfa_codigos.html"

    def _bloqueado(self, request):
        """Quem já tem dispositivo confirmado não pode cadastrar outro sem verificar antes
        (senão, quem roubasse só a senha poderia cadastrar o próprio autenticador)."""
        return _confirmado(request.user) is not None

    def _dispositivo(self, usuario):
        dispositivo = TOTPDevice.objects.filter(user=usuario, confirmed=False).first()
        if dispositivo is None:
            dispositivo = TOTPDevice.objects.create(
                user=usuario, name=NOME_DISPOSITIVO, confirmed=False
            )
        return dispositivo

    def _contexto(self, request, dispositivo, **extra):
        qr = segno.make(dispositivo.config_url, error="m")
        svg = qr.svg_inline(scale=5, title="Código QR para o aplicativo autenticador")
        chave = base64.b32encode(dispositivo.bin_key).decode()
        # SVG gerado pelo segno; test_qr_nao_leva_dado_do_usuario_para_o_html garante que nada
        # do usuário entra nele.
        return {"qr": mark_safe(svg), "chave": chave, "next": _destino(request), **extra}  # noqa: S308 # nosec B308 B703

    def get(self, request):
        if self._bloqueado(request):
            return redirect(_com_next("identidade:mfa", _destino(request)))
        dispositivo = self._dispositivo(request.user)
        return render(request, self.template, self._contexto(request, dispositivo))

    def post(self, request):
        if self._bloqueado(request):
            return redirect(_com_next("identidade:mfa", _destino(request)))
        usuario = request.user
        dispositivo = self._dispositivo(usuario)
        token = (request.POST.get("codigo") or "").strip().replace(" ", "")[:32]
        if not token or not dispositivo.verify_token(token):
            registrar("mfa.falhou", "Usuario", usuario.pk, usuario=usuario, request=request)
            contexto = self._contexto(request, dispositivo, erro=True)
            return render(request, self.template, contexto, status=400)
        dispositivo.confirmed = True
        dispositivo.save(update_fields=["confirmed"])
        otp_login(request, dispositivo)
        codigos = self._gerar_codigos(usuario)
        registrar("mfa.configurado", "Usuario", usuario.pk, usuario=usuario, request=request)
        contexto = {"codigos": codigos, "next": _destino(request)}
        return render(request, self.template_codigos, contexto)

    def _gerar_codigos(self, usuario):
        """Cria os códigos de recuperação (substituindo os antigos). Só aparecem agora."""
        StaticDevice.objects.filter(user=usuario).delete()
        dispositivo = StaticDevice.objects.create(
            user=usuario, name=NOME_RECUPERACAO, confirmed=True
        )
        codigos = []
        for _ in range(settings.MFA_CODIGOS_DE_RECUPERACAO):
            token = StaticToken.random_token()
            dispositivo.token_set.create(token=token)
            codigos.append(token)
        return codigos


@_protegida
class EmailView(View):
    """Perda do autenticador e dos códigos: um código de uso único vai para o e-mail da conta.

    O código não libera o acesso: ele remove o segundo fator antigo e leva ao cadastro de um
    novo. O dispositivo de e-mail fica `confirmed=False` para nunca valer como segundo fator.
    """

    template = "identidade/mfa_email.html"

    def dispatch(self, request, *args, **kwargs):
        usuario = request.user
        if (
            not _email_disponivel(usuario)
            or mfa.verificado(usuario)
            or not mfa.tem_dispositivo(usuario)
        ):
            return redirect(_com_next("identidade:mfa", _destino(request)))
        return super().dispatch(request, *args, **kwargs)

    def _responder(self, request, status=200, **extra):
        return render(request, self.template, {"next": _destino(request), **extra}, status=status)

    def get(self, request):
        return self._responder(request)

    def post(self, request):
        if request.POST.get("acao") == "enviar":
            return self._enviar(request)
        return self._confirmar(request)

    @transaction.atomic
    def _enviar(self, request):
        usuario = request.user
        # Trava a conta: pedidos simultâneos contam e enviam um de cada vez.
        get_user_model()._default_manager.select_for_update().get(pk=usuario.pk)
        recentes = RegistroAuditoria.objects.filter(
            acao="mfa.email_enviado",
            entidade_id=str(usuario.pk),
            criado_em__gte=timezone.now() - timedelta(hours=1),
        ).count()
        dispositivo, _ = EmailDevice.objects.get_or_create(
            user=usuario, name=NOME_EMAIL, defaults={"confirmed": False}
        )
        permitido, _ = dispositivo.generate_is_allowed()
        if recentes >= settings.MFA_EMAIL_MAX_POR_HORA or not permitido:
            return self._responder(request, 429, enviado=True, aguarde=True)
        try:
            dispositivo.generate_challenge()
        except Exception:
            logger.exception("Falha ao enviar o código de recuperação do MFA")
            return self._responder(request, 503, falha_envio=True)
        registrar("mfa.email_enviado", "Usuario", usuario.pk, usuario=usuario, request=request)
        return self._responder(request, enviado=True)

    def _confirmar(self, request):
        usuario = request.user
        token = (request.POST.get("codigo") or "").strip().replace(" ", "")[:32]
        dispositivo = EmailDevice.objects.filter(user=usuario, name=NOME_EMAIL).first()
        if not token or dispositivo is None or not dispositivo.verify_token(token):
            registrar("mfa.falhou", "Usuario", usuario.pk, usuario=usuario, request=request)
            return self._responder(request, 400, enviado=True, erro=True)
        recuperacao.remover_segundo_fator(usuario, manter_sessao=request.session.session_key)
        registrar(
            "mfa.recuperado_por_email", "Usuario", usuario.pk, usuario=usuario, request=request
        )
        send_mail(
            "Aprendix: verificação em duas etapas redefinida",
            "O autenticador da sua conta foi removido por um código enviado a este e-mail. "
            "Se não foi você, troque sua senha e avise o suporte.",
            None,
            [usuario.email],
            fail_silently=True,
        )
        return redirect(_com_next("identidade:mfa_configurar", _destino(request)))
