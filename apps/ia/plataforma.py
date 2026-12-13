"""Painel da plataforma: configuração global da IA (somente superusuário com MFA).

Precedência: se existir a linha do painel, ela manda; senão valem as variáveis de ambiente.
A chave da API é só de escrita: entra cifrada, nunca é exibida, e a auditoria registra apenas
que ela mudou. O botão de teste envia um texto fixo, sem dado de ninguém.
"""

from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404
from django.utils import timezone

from apps.auditoria.models import RegistroAuditoria
from apps.auditoria.services import registrar
from apps.identidade import mfa

from . import segredos
from .models import ConfiguracaoPlataformaIA
from .provedores import ProvedorGemini, ProvedorSimulado

PROVEDORES_VALIDOS = ("simulado", "gemini")
PLANOS_VALIDOS = ("gratuito", "pago")
INTERVALO_TESTE = timedelta(seconds=10)


@dataclass(frozen=True)
class Efetiva:
    habilitada: bool
    provedor: str
    modelo: str
    plano: str
    chave: str  # nunca logar nem exibir
    origem: str  # "painel" | "ambiente"


def linha():
    return ConfiguracaoPlataformaIA.objects.filter(pk=1).first()


def efetiva():
    c = linha()
    if c is None:
        return Efetiva(
            bool(getattr(settings, "IA_HABILITADA", False)),
            getattr(settings, "IA_PROVEDOR", "simulado"),
            getattr(settings, "GEMINI_MODELO", ""),
            getattr(settings, "GEMINI_PLANO", ""),
            getattr(settings, "GEMINI_API_KEY", ""),
            "ambiente",
        )
    chave = ""
    if c.chave_cifrada:
        try:
            chave = segredos.decifrar(c.chave_cifrada)
        except segredos.SegredoIndisponivel:
            chave = ""  # sem chave utilizável: o provedor recusa e a IA falha de forma segura
    elif c.provedor == "gemini":
        chave = getattr(settings, "GEMINI_API_KEY", "")  # chave só no ambiente
    return Efetiva(c.habilitada, c.provedor, c.modelo, c.plano, chave, "painel")


def habilitada_globalmente():
    return efetiva().habilitada


def provedor_da_configuracao():
    e = efetiva()
    if e.provedor == "gemini":
        return ProvedorGemini(e.chave, e.modelo)
    return ProvedorSimulado()


def _exigir_superusuario(usuario):
    if not (usuario.is_authenticated and usuario.is_active and usuario.is_superuser):
        raise Http404  # não revela que o painel existe
    if mfa.pendente(usuario):
        raise PermissionDenied


def situacao(usuario):
    """Dados para a tela, sem o segredo."""
    _exigir_superusuario(usuario)
    c = linha()
    return {
        "linha": c,
        "efetiva": efetiva(),
        "cifra_disponivel": segredos.disponivel(),
        "chave_no_ambiente": bool(getattr(settings, "GEMINI_API_KEY", "")),
    }


def salvar(
    usuario,
    *,
    habilitada,
    provedor,
    modelo="",
    plano="",
    aceita_gratuito=False,
    nova_chave="",
    remover_chave=False,
    request=None,
):
    _exigir_superusuario(usuario)
    modelo, plano, nova_chave = (modelo or "").strip(), (plano or "").strip(), nova_chave or ""
    if provedor not in PROVEDORES_VALIDOS:
        raise ValidationError("Provedor desconhecido.")
    if len(modelo) > 80 or any(ch.isspace() for ch in modelo):
        raise ValidationError("Modelo inválido (sem espaços, até 80 caracteres).")
    if nova_chave and (len(nova_chave) > 200 or any(ch.isspace() for ch in nova_chave)):
        raise ValidationError("A chave tem formato inválido.")
    if provedor == "gemini":
        if not modelo:
            raise ValidationError("Informe o modelo do Gemini disponível na sua conta.")
        if plano not in PLANOS_VALIDOS:
            raise ValidationError("Declare o plano: gratuito ou pago.")
        if habilitada and plano == "gratuito" and not aceita_gratuito:
            raise ValidationError(
                "Para usar o plano gratuito é preciso aceitar os riscos descritos abaixo."
            )
    elif habilitada and not settings.DEBUG:
        raise ValidationError("O provedor simulado só pode ficar ligado em desenvolvimento.")
    if nova_chave and not segredos.disponivel():
        raise ValidationError(
            "Defina SEGREDOS_CHAVES no ambiente para guardar a chave aqui; "
            "ou configure GEMINI_API_KEY no ambiente."
        )
    with transaction.atomic():
        c = ConfiguracaoPlataformaIA.objects.select_for_update().filter(pk=1).first()
        c = c or ConfiguracaoPlataformaIA(pk=1)
        antes = {
            "habilitada": c.habilitada,
            "provedor": c.provedor,
            "modelo": c.modelo,
            "plano": c.plano,
            "tem_segredo": bool(c.chave_cifrada),
        }
        c.habilitada, c.provedor, c.modelo, c.plano = bool(habilitada), provedor, modelo, plano
        c.aceita_gratuito = bool(aceita_gratuito) and plano == "gratuito"
        chave_mudou = False
        if remover_chave:
            c.chave_cifrada, c.chave_final, chave_mudou = "", "", True
        if nova_chave:
            c.chave_cifrada, c.chave_final, chave_mudou = (
                segredos.cifrar(nova_chave),
                nova_chave[-4:],
                True,
            )
        if habilitada and provedor == "gemini":
            tem_chave = bool(c.chave_cifrada or getattr(settings, "GEMINI_API_KEY", ""))
            if not tem_chave:
                raise ValidationError("Informe a chave da API (ou defina GEMINI_API_KEY).")
        c.atualizado_por = usuario
        c.save()
        registrar(
            "ia.plataforma_configurada",
            "ConfiguracaoPlataformaIA",
            1,
            usuario=usuario,
            antes=antes,
            depois={
                "habilitada": c.habilitada,
                "provedor": c.provedor,
                "modelo": c.modelo,
                "plano": c.plano,
                "tem_segredo": bool(c.chave_cifrada),
                "aceita_gratuito": c.aceita_gratuito,
            },
            contexto={"segredo_alterado": chave_mudou},
            request=request,
        )
    return c


def testar(usuario, *, request=None):
    """Envia um texto fixo ao provedor configurado. Devolve (ok, mensagem). Sem dado de ninguém."""
    _exigir_superusuario(usuario)
    agora = timezone.now()
    if RegistroAuditoria.objects.filter(
        acao="ia.teste_conexao", usuario_id=usuario.pk, criado_em__gte=agora - INTERVALO_TESTE
    ).exists():
        raise ValidationError("Aguarde alguns segundos antes de testar de novo.")
    e = efetiva()
    try:
        if e.provedor == "gemini":
            resposta = ProvedorGemini(e.chave, e.modelo).gerar(
                "Responda apenas com a palavra OK.", "teste de conexão"
            )
        else:
            resposta = ProvedorSimulado().gerar("teste", "teste")
        ok = bool(resposta.texto.strip())
    except Exception:  # noqa: BLE001 - qualquer falha vira "não funcionou", sem detalhe
        ok = False
    registrar(
        "ia.teste_conexao",
        "ConfiguracaoPlataformaIA",
        1,
        usuario=usuario,
        contexto={"provedor": e.provedor, "ok": ok, "origem": e.origem},
        request=request,
    )
    if ok:
        return True, "Conexão funcionou: o provedor respondeu."
    return False, (
        "Não funcionou. Confira a chave, o modelo e o plano; veja se a cota do provedor "
        "não acabou. (Por segurança, o detalhe do erro não é exibido.)"
    )
