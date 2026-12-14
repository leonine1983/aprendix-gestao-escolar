"""Planejamento pedagógico: planos de aula por disciplina da turma.

Regras (testadas):
- escreve (criar/editar/publicar) só o professor ATRIBUÍDO à disciplina; não há exceção para
  gestão (ela lê, não assina o plano do professor);
- rascunho: só o autor vê; publicado: autor e coordenador/gestor/administrador da escola leem;
  secretaria e outros professores não veem; aluno/responsável não veem (uso interno);
- editar cria nova versão (as antigas ficam); data dentro do ano letivo da turma;
- texto puro; auditoria só com ids, estado e tamanhos.
"""

import datetime
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404

from apps.auditoria.services import registrar
from apps.estrutura_academica.models import TurmaDisciplina
from apps.identidade import mfa
from apps.instituicoes import policies
from apps.instituicoes.models import Papel

from .models import Estado, PlanoDeAula, PlanoVersao

PAPEIS_LEITORES = frozenset({Papel.ADMIN_REDE, Papel.GESTOR, Papel.COORDENADOR})
LIMITE_ESCOLA = 200
MAX_TEMA, MAX_OBJETIVOS, MAX_ATIVIDADES = 120, 2000, 3000
_CONTROLE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _texto(valor, maximo, rotulo):
    valor = _CONTROLE.sub("", valor if isinstance(valor, str) else "").strip()
    if not valor:
        raise ValidationError(f"Informe {rotulo}.")
    if len(valor) > maximo:
        raise ValidationError(f"{rotulo.capitalize()} passa de {maximo} caracteres.")
    return valor


def _data(valor, ano):
    if isinstance(valor, str):
        try:
            valor = datetime.date.fromisoformat(valor)
        except ValueError as exc:
            raise ValidationError("Informe uma data válida.") from exc
    if not isinstance(valor, datetime.date) or isinstance(valor, datetime.datetime):
        raise ValidationError("Informe uma data válida.")
    if not ano.inicio <= valor <= ano.fim:
        raise ValidationError("A data precisa estar dentro do ano letivo da turma.")
    return valor


def _equipe_ok(usuario):
    return policies._autenticado(usuario) and not mfa.pendente(usuario)


def _grade_do_escopo(usuario, grade_id):
    if not _equipe_ok(usuario):
        raise PermissionDenied
    try:
        return TurmaDisciplina.objects.select_related(
            "turma__escola", "turma__ano_letivo", "disciplina"
        ).get(pk=int(grade_id), turma__escola__in=policies.escolas_acessiveis(usuario))
    except (TurmaDisciplina.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc


def _e_titular(usuario, grade):
    return grade.professor_id == usuario.pk and Papel.PROFESSOR in policies.papeis_na_escola(
        usuario, grade.turma.escola
    )


def _e_leitor(usuario, escola):
    return bool(policies.papeis_na_escola(usuario, escola) & PAPEIS_LEITORES)


def _pode_ler(usuario, plano):
    grade = plano.grade
    if plano.autor_id == usuario.pk:
        return True
    return plano.estado == Estado.PUBLICADO and _e_leitor(usuario, grade.turma.escola)


def _obter(usuario, plano_id):
    """Plano visível ao usuário, senão 404 (não revela que existe)."""
    if not _equipe_ok(usuario):
        raise PermissionDenied
    try:
        plano = PlanoDeAula.objects.select_related(
            "grade__turma__escola", "grade__turma__ano_letivo", "grade__disciplina"
        ).get(
            pk=int(plano_id),
            grade__turma__escola__in=policies.escolas_acessiveis(usuario),
        )
    except (PlanoDeAula.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    if not _pode_ler(usuario, plano):
        raise Http404
    return plano


def _auditar(acao, plano, usuario, request, **contexto):
    registrar(
        acao,
        "PlanoDeAula",
        plano.pk,
        usuario=usuario,
        escola_id=plano.grade.turma.escola_id,
        contexto={"grade_id": plano.grade_id, "versao": plano.versao, **contexto},
        request=request,
    )


def exigir_titular(usuario, grade_id):
    """404 fora do escopo, 403 se não for o professor atribuído (a API chama antes de validar)."""
    if not _e_titular(usuario, _grade_do_escopo(usuario, grade_id)):
        raise PermissionDenied


def exigir_autor(usuario, plano_id):
    """404 se não puder ver o plano, 403 se não for o autor ainda titular."""
    plano = _obter(usuario, plano_id)
    if plano.autor_id != usuario.pk or not _e_titular(usuario, plano.grade):
        raise PermissionDenied


@transaction.atomic
def criar(usuario, grade_id, data, tema, objetivos, atividades, *, publicar=False, request=None):
    grade = _grade_do_escopo(usuario, grade_id)
    if not _e_titular(usuario, grade):
        raise PermissionDenied
    campos = {
        "data": _data(data, grade.turma.ano_letivo),
        "tema": _texto(tema, MAX_TEMA, "o tema"),
        "objetivos": _texto(objetivos, MAX_OBJETIVOS, "os objetivos"),
        "atividades": _texto(atividades, MAX_ATIVIDADES, "as atividades"),
    }
    estado = Estado.PUBLICADO if publicar else Estado.RASCUNHO
    plano = PlanoDeAula.objects.create(grade=grade, autor=usuario, estado=estado, **campos)
    PlanoVersao.objects.create(plano=plano, numero=1, editado_por=usuario, **campos)
    _auditar("plano.criado", plano, usuario, request, estado=estado)
    return plano


@transaction.atomic
def editar(usuario, plano_id, data, tema, objetivos, atividades, *, request=None):
    plano = PlanoDeAula.objects.select_for_update().get(pk=_obter(usuario, plano_id).pk)
    plano = _obter(usuario, plano.pk)
    if plano.autor_id != usuario.pk or not _e_titular(usuario, plano.grade):
        raise PermissionDenied  # só o autor, enquanto ainda é o professor da disciplina
    campos = {
        "data": _data(data, plano.grade.turma.ano_letivo),
        "tema": _texto(tema, MAX_TEMA, "o tema"),
        "objetivos": _texto(objetivos, MAX_OBJETIVOS, "os objetivos"),
        "atividades": _texto(atividades, MAX_ATIVIDADES, "as atividades"),
    }
    if all(getattr(plano, k) == v for k, v in campos.items()):
        return plano
    plano.versao += 1
    for k, v in campos.items():
        setattr(plano, k, v)
    plano.save()
    PlanoVersao.objects.create(plano=plano, numero=plano.versao, editado_por=usuario, **campos)
    _auditar("plano.editado", plano, usuario, request, estado=plano.estado)
    return plano


@transaction.atomic
def publicar(usuario, plano_id, *, request=None):
    plano = PlanoDeAula.objects.select_for_update().get(pk=_obter(usuario, plano_id).pk)
    plano = _obter(usuario, plano.pk)
    if plano.autor_id != usuario.pk or not _e_titular(usuario, plano.grade):
        raise PermissionDenied
    if plano.estado != Estado.PUBLICADO:
        plano.estado = Estado.PUBLICADO
        plano.save(update_fields=["estado", "atualizado_em"])
        _auditar("plano.publicado", plano, usuario, request)
    return plano


def ler(usuario, plano_id):
    return _obter(usuario, plano_id)


def historico(usuario, plano_id):
    plano = _obter(usuario, plano_id)
    return plano, list(plano.versoes.select_related("editado_por"))


def da_disciplina(usuario, grade_id):
    """Planos da disciplina que o usuário pode ver: o titular vê todos os seus (inclui
    rascunhos); leitores veem só os publicados."""
    grade = _grade_do_escopo(usuario, grade_id)
    consulta = PlanoDeAula.objects.filter(grade=grade)
    if grade.professor_id == usuario.pk and _e_titular(usuario, grade):
        return grade, consulta.filter(autor=usuario)
    if _e_leitor(usuario, grade.turma.escola):
        return grade, consulta.filter(estado=Estado.PUBLICADO)
    raise PermissionDenied


def da_escola(usuario, escola_id, *, de=None, ate=None):
    """Planos PUBLICADOS da escola para coordenação/gestão (limite LIMITE_ESCOLA)."""
    if not _equipe_ok(usuario):
        raise PermissionDenied
    escola = policies.obter_escola(usuario, escola_id)
    if not _e_leitor(usuario, escola):
        raise PermissionDenied
    consulta = PlanoDeAula.objects.filter(
        grade__turma__escola=escola, estado=Estado.PUBLICADO
    ).select_related("grade__turma", "grade__disciplina", "autor")
    if de:
        consulta = consulta.filter(data__gte=de)
    if ate:
        consulta = consulta.filter(data__lte=ate)
    return escola, consulta[:LIMITE_ESCOLA]
