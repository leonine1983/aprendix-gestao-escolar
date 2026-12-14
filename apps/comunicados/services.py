"""Comunicados: quem publica, quem recebe, edição com histórico e confirmação de leitura.

Regras (todas testadas):
- publica para a escola toda: administrador da rede, gestor, secretaria e coordenador da escola;
  para uma turma: os mesmos e o professor atribuído a uma disciplina daquela turma;
- recebem (aluno ou responsável) quem tem matrícula ATIVA na turma (ou na escola, se o aviso é
  da escola toda); a equipe da escola lê, mas não "confirma leitura";
- editar cria uma nova versão (as antigas ficam); quem leu a versão anterior volta a "pendente";
- só autor, gestão, secretaria e coordenador editam, arquivam e veem quem leu;
- texto puro; a auditoria guarda só ids e tamanhos.
"""

import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone

from apps.auditoria.services import registrar
from apps.estrutura_academica.models import Turma, TurmaDisciplina
from apps.estudantes.policies import estudantes_do_aluno
from apps.identidade import mfa
from apps.instituicoes import policies
from apps.instituicoes.models import Papel
from apps.matriculas.models import Matricula, Situacao
from apps.responsaveis.policies import estudantes_do_responsavel

from .models import Comunicado, ComunicadoVersao, LeituraComunicado

PAPEIS_DA_ESCOLA = frozenset(policies.PAPEIS_SECRETARIA | {Papel.COORDENADOR})
MAX_TITULO, MAX_CORPO = 120, 5000
LIMITE_ACOMPANHAMENTO = 500
_CONTROLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _texto(valor, maximo, rotulo):
    valor = _CONTROLE.sub("", valor if isinstance(valor, str) else "").strip()
    if not valor:
        raise ValidationError(f"Informe {rotulo}.")
    if len(valor) > maximo:
        raise ValidationError(f"{rotulo.capitalize()} passa de {maximo} caracteres.")
    return valor


def _equipe_ok(usuario):
    return policies._autenticado(usuario) and not mfa.pendente(usuario)


def _professor_da_turma(usuario, turma):
    return TurmaDisciplina.objects.filter(turma=turma, professor=usuario).exists()


def _pode_publicar(usuario, escola, turma):
    papeis = policies.papeis_na_escola(usuario, escola)
    if papeis & PAPEIS_DA_ESCOLA:
        return True
    return turma is not None and Papel.PROFESSOR in papeis and _professor_da_turma(usuario, turma)


def _pode_gerir(usuario, c):
    if c.autor_id == usuario.pk:
        return _pode_publicar(usuario, c.escola, c.turma)  # autor que perdeu o papel não edita
    return bool(policies.papeis_na_escola(usuario, c.escola) & PAPEIS_DA_ESCOLA)


@transaction.atomic
def publicar(usuario, escola_id, titulo, corpo, *, turma_id=None, request=None):
    if not _equipe_ok(usuario):
        raise PermissionDenied
    escola = policies.obter_escola(usuario, escola_id)  # 404 fora do escopo
    turma = None
    if turma_id not in (None, ""):
        try:
            turma = Turma.objects.get(pk=int(turma_id), escola=escola)
        except (Turma.DoesNotExist, ValueError, TypeError) as exc:
            raise Http404 from exc
    if not _pode_publicar(usuario, escola, turma):
        raise PermissionDenied
    titulo = _texto(titulo, MAX_TITULO, "o título")
    corpo = _texto(corpo, MAX_CORPO, "a mensagem")
    c = Comunicado.objects.create(
        escola=escola, turma=turma, autor=usuario, titulo=titulo, corpo=corpo
    )
    ComunicadoVersao.objects.create(
        comunicado=c, numero=1, titulo=titulo, corpo=corpo, editado_por=usuario
    )
    registrar(
        "comunicado.publicado",
        "Comunicado",
        c.pk,
        usuario=usuario,
        escola_id=escola.pk,
        contexto={"turma_id": turma.pk if turma else None, "tamanho": len(corpo)},
        request=request,
    )
    return c


def _obter_da_equipe(usuario, comunicado_id):
    if not _equipe_ok(usuario):
        raise PermissionDenied
    try:
        return Comunicado.objects.select_related("escola", "turma").get(
            pk=int(comunicado_id), escola__in=policies.escolas_acessiveis(usuario)
        )
    except (Comunicado.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc


@transaction.atomic
def editar(usuario, comunicado_id, titulo, corpo, *, request=None):
    c = _obter_da_equipe(usuario, comunicado_id)
    c = Comunicado.objects.select_for_update().get(pk=c.pk)
    if not _pode_gerir(usuario, c):
        raise PermissionDenied
    if c.arquivado_em:
        raise ValidationError("Comunicado arquivado não pode ser editado.")
    titulo = _texto(titulo, MAX_TITULO, "o título")
    corpo = _texto(corpo, MAX_CORPO, "a mensagem")
    if (titulo, corpo) == (c.titulo, c.corpo):
        return c  # nada mudou: não cria versão
    c.versao += 1
    c.titulo, c.corpo = titulo, corpo
    c.save()
    ComunicadoVersao.objects.create(
        comunicado=c, numero=c.versao, titulo=titulo, corpo=corpo, editado_por=usuario
    )
    registrar(
        "comunicado.editado",
        "Comunicado",
        c.pk,
        usuario=usuario,
        escola_id=c.escola_id,
        contexto={"versao": c.versao, "tamanho": len(corpo)},
        request=request,
    )
    return c


@transaction.atomic
def arquivar(usuario, comunicado_id, *, request=None):
    c = _obter_da_equipe(usuario, comunicado_id)
    c = Comunicado.objects.select_for_update().get(pk=c.pk)
    if not _pode_gerir(usuario, c):
        raise PermissionDenied
    if c.arquivado_em is None:
        c.arquivado_em = timezone.now()
        c.save(update_fields=["arquivado_em", "atualizado_em"])
        registrar(
            "comunicado.arquivado",
            "Comunicado",
            c.pk,
            usuario=usuario,
            escola_id=c.escola_id,
            request=request,
        )
    return c


def da_escola(usuario, escola_id, *, incluir_arquivados=False):
    """Comunicados da escola para a equipe (qualquer papel na escola)."""
    if not _equipe_ok(usuario):
        raise PermissionDenied
    escola = policies.obter_escola(usuario, escola_id)
    consulta = Comunicado.objects.filter(escola=escola).select_related("turma", "autor")
    if not incluir_arquivados:
        consulta = consulta.filter(arquivado_em__isnull=True)
    return escola, consulta


def historico(usuario, comunicado_id):
    c = _obter_da_equipe(usuario, comunicado_id)
    if not _pode_gerir(usuario, c):
        raise PermissionDenied
    return c, list(c.versoes.select_related("editado_por"))


def ler_como_equipe(usuario, comunicado_id):
    return _obter_da_equipe(usuario, comunicado_id)


# --- Destinatários (aluno ou responsável) ------------------------------------------------------


def estudantes_da_conta(usuario):
    ids = set(estudantes_do_aluno(usuario).values_list("pk", flat=True))
    ids |= set(estudantes_do_responsavel(usuario).values_list("pk", flat=True))
    return ids


def caixa_de_entrada(usuario):
    """Comunicados não arquivados que a conta (aluno ou responsável) deve receber, com a
    situação da leitura: (comunicado, estado) em que estado é 'nova', 'atualizada' ou 'lida'."""
    if usuario is None or not usuario.is_authenticated or not usuario.is_active:
        return []
    estudantes = estudantes_da_conta(usuario)
    if not estudantes:
        return []
    pares = Matricula.objects.filter(estudante_id__in=estudantes, situacao=Situacao.ATIVA)
    turmas = set(pares.values_list("turma_id", flat=True))
    escolas = set(pares.values_list("turma__escola_id", flat=True))
    consulta = (
        Comunicado.objects.filter(arquivado_em__isnull=True)
        .filter(Q(turma__isnull=True, escola_id__in=escolas) | Q(turma_id__in=turmas))
        .select_related("escola", "turma", "autor")
    )
    lidas = dict(
        LeituraComunicado.objects.filter(usuario=usuario, comunicado__in=consulta).values_list(
            "comunicado_id", "versao"
        )
    )
    itens = []
    for c in consulta:
        v = lidas.get(c.pk)
        itens.append((c, "nova" if v is None else "lida" if v >= c.versao else "atualizada"))
    return itens


def obter_para_destinatario(usuario, comunicado_id):
    try:
        pk = int(comunicado_id)
    except (ValueError, TypeError) as exc:
        raise Http404 from exc
    for c, estado in caixa_de_entrada(usuario):
        if c.pk == pk:
            return c, estado
    raise Http404


def confirmar_leitura(usuario, comunicado_id, *, request=None):
    """Idempotente. Se o comunicado mudou desde a leitura, passa a valer a versão atual."""
    c, _ = obter_para_destinatario(usuario, comunicado_id)
    for _tentativa in range(2):
        try:
            with transaction.atomic():
                leitura, criada = LeituraComunicado.objects.select_for_update().get_or_create(
                    comunicado=c, usuario=usuario, defaults={"versao": c.versao}
                )
                if not criada and leitura.versao < c.versao:
                    leitura.versao = c.versao
                    leitura.save(update_fields=["versao", "lido_em"])
            return leitura
        except IntegrityError:  # duas confirmações simultâneas: a outra venceu; tenta ler
            continue
    return LeituraComunicado.objects.get(comunicado=c, usuario=usuario)


def acompanhamento(usuario, comunicado_id):
    """Quem recebeu e quem já confirmou (versão atual). Só autor/gestão/secretaria/coordenação.
    Devolve (comunicado, linhas, total) com no máximo LIMITE_ACOMPANHAMENTO linhas."""
    c = _obter_da_equipe(usuario, comunicado_id)
    if not _pode_gerir(usuario, c):
        raise PermissionDenied
    matriculas = Matricula.objects.filter(situacao=Situacao.ATIVA).select_related("estudante")
    matriculas = (
        matriculas.filter(turma=c.turma)
        if c.turma_id
        else matriculas.filter(turma__escola=c.escola)
    )
    total = matriculas.count()
    matriculas = list(matriculas.order_by("estudante__nome_completo")[:LIMITE_ACOMPANHAMENTO])
    ids = [m.estudante_id for m in matriculas]
    from apps.estudantes.models import Estudante
    from apps.responsaveis.models import VinculoResponsavel

    contas_aluno = dict(
        Estudante.objects.filter(pk__in=ids, conta__isnull=False).values_list("pk", "conta_id")
    )
    contas_resp = {}
    for estudante_id, conta_id in VinculoResponsavel.objects.filter(
        estudante_id__in=ids, responsavel__conta__isnull=False
    ).values_list("estudante_id", "responsavel__conta_id"):
        contas_resp.setdefault(estudante_id, set()).add(conta_id)
    lidas = {
        usuario_id
        for usuario_id in LeituraComunicado.objects.filter(
            comunicado=c, versao__gte=c.versao
        ).values_list("usuario_id", flat=True)
    }
    linhas = []
    for m in matriculas:
        aluno = contas_aluno.get(m.estudante_id)
        resp = contas_resp.get(m.estudante_id, set())
        linhas.append(
            {
                "estudante": m.estudante.nome_completo,
                "aluno_confirmou": aluno in lidas if aluno else None,
                "responsavel_confirmou": bool(resp & lidas) if resp else None,
            }
        )
    return c, linhas, total
