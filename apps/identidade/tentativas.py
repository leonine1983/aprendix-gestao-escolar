"""Limite de tentativas de login.

Regras:
- Falhas são contadas por e-mail (sem diferenciar caixa) e por IP, numa janela
  deslizante. Um login bem-sucedido zera a contagem daquele e-mail.
- Vale para e-mails que não existem: o comportamento é igual para contas reais e
  inexistentes, então o limite não revela quais contas existem.
- Enquanto bloqueado, a senha nem é verificada (acertar durante o bloqueio não ajuda).
- O IP é só o REMOTE_ADDR. X-Forwarded-For é forjável; atrás de proxy confiável isso
  é decisão de implantação (Fase 10).

Limitação conhecida: a contagem não é atômica. Requisições paralelas podem ultrapassar
o limite por uma margem pequena. É um limite brando, não um contador exato.
Contrapartida aceita: um atacante pode bloquear temporariamente uma conta alheia
(negação de serviço limitada à janela); a janela é curta de propósito.
"""

from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from apps.auditoria.ip import ip_do_cliente

from .models import TentativaLogin

TAMANHO_MAX_EMAIL = 254


def normalizar_email(valor):
    return (valor or "").strip().lower()[:TAMANHO_MAX_EMAIL]


def ip_da_requisicao(request):
    return ip_do_cliente(request)


def _falhas_desde(filtro, inicio_janela, email=None):
    consulta = TentativaLogin.objects.filter(**filtro, criado_em__gte=inicio_janela)
    if email is not None:
        ultimo_sucesso = (
            TentativaLogin.objects.filter(email=email, sucesso=True, criado_em__gte=inicio_janela)
            .order_by("-criado_em")
            .values_list("criado_em", flat=True)
            .first()
        )
        if ultimo_sucesso is not None:
            consulta = consulta.filter(criado_em__gt=ultimo_sucesso)
    return consulta.filter(sucesso=False).count()


def bloqueado(email, ip):
    inicio = timezone.now() - timedelta(seconds=settings.LOGIN_JANELA_SEGUNDOS)
    email = normalizar_email(email)
    if email and _falhas_desde({"email": email}, inicio, email) >= settings.LOGIN_MAX_FALHAS_EMAIL:
        return True
    return bool(ip) and _falhas_desde({"ip": ip}, inicio) >= settings.LOGIN_MAX_FALHAS_IP


def registrar_tentativa(email, ip, *, sucesso):
    return TentativaLogin.objects.create(email=normalizar_email(email), ip=ip, sucesso=sucesso)
