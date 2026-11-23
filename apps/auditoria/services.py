"""Ponto único para gravar auditoria.

A sanitização remove valores de chaves sabidamente sensíveis. Ela é uma rede de
segurança, não um substitutivo: quem chama deve registrar só o que é necessário.
"""

from .models import RegistroAuditoria

CHAVES_SENSIVEIS = ("password", "senha", "token", "secret", "chave", "authorization", "cookie")
MASCARA = "[removido]"


def sanitizar(valor):
    if isinstance(valor, dict):
        return {
            chave: (
                MASCARA
                if any(s in str(chave).lower() for s in CHAVES_SENSIVEIS)
                else sanitizar(item)
            )
            for chave, item in valor.items()
        }
    if isinstance(valor, list | tuple):
        return [sanitizar(item) for item in valor]
    return valor


def _ip(request):
    # Só REMOTE_ADDR: X-Forwarded-For é forjável e só vale atrás de proxy confiável
    # configurado explicitamente (decisão de implantação, Fase 10).
    return request.META.get("REMOTE_ADDR") if request is not None else None


def registrar(
    acao,
    entidade,
    entidade_id="",
    *,
    usuario=None,
    escola_id=None,
    antes=None,
    depois=None,
    contexto=None,
    request=None,
):
    if usuario is None and request is not None:
        candidato = getattr(request, "user", None)
        if candidato is not None and candidato.is_authenticated:
            usuario = candidato
    return RegistroAuditoria.objects.create(
        usuario_id=usuario.pk if usuario else None,
        usuario_email=usuario.email if usuario else "",
        acao=acao,
        entidade=entidade,
        entidade_id=str(entidade_id),
        escola_id=escola_id,
        antes=sanitizar(antes) if antes is not None else None,
        depois=sanitizar(depois) if depois is not None else None,
        contexto=sanitizar(contexto or {}),
        ip=_ip(request),
        id_requisicao=getattr(request, "id_requisicao", "") if request is not None else "",
    )
