"""Registro de frequência por aula.

Quem pode: o professor atribuído àquela disciplina da turma (e só ele entre os
professores) ou secretaria/gestor/admin da rede na escola da turma. Só vale para
matrículas da própria turma que estavam vigentes na data da aula. Cada alteração é
auditada com o antes e o depois (por id de matrícula, sem nomes).
"""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.http import Http404
from django.utils import timezone

from apps.auditoria.services import registrar
from apps.estrutura_academica.calendario import e_dia_letivo
from apps.estrutura_academica.models import TurmaDisciplina
from apps.instituicoes import policies
from apps.instituicoes.models import Papel
from apps.matriculas.models import Matricula

from .models import Aula, Frequencia, Presenca


def obter_grade(usuario, turma_disciplina_id):
    """Disciplina da grade dentro do escopo do usuário (senão 404)."""
    try:
        return TurmaDisciplina.objects.select_related("turma__escola", "turma__ano_letivo").get(
            pk=turma_disciplina_id, turma__escola__in=policies.escolas_acessiveis(usuario)
        )
    except (TurmaDisciplina.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc


def exigir_pode_lancar(usuario, grade):
    """Professor só nas disciplinas atribuídas a ele; administração da escola em todas."""
    escola = grade.turma.escola
    papeis = policies.papeis_na_escola(usuario, escola)
    if papeis & policies.PAPEIS_SECRETARIA:
        return
    if Papel.PROFESSOR in papeis and grade.professor_id == usuario.pk:
        return
    raise PermissionDenied


def _vigente_na_data(matricula, data):
    fim = matricula.data_fim
    return matricula.data_inicio <= data and (fim is None or data <= fim)


@transaction.atomic
def registrar_frequencia(usuario, turma_disciplina_id, data, marcacoes, *, numero=1, request=None):
    """Grava (ou corrige) a frequência de uma aula.

    `marcacoes` é {matricula_id: situacao}. Tudo ou nada: se qualquer item for inválido,
    nada é gravado. Devolve a aula.
    """
    grade = obter_grade(usuario, turma_disciplina_id)
    exigir_pode_lancar(usuario, grade)

    ano = grade.turma.ano_letivo
    if data is None or not (ano.inicio <= data <= ano.fim):
        raise ValidationError("Data fora do ano letivo.")
    if not e_dia_letivo(grade.turma.escola, data):
        raise ValidationError("A data não é dia letivo.")
    if data > timezone.localdate():
        raise ValidationError("Não é possível lançar frequência de data futura.")
    if not isinstance(numero, int) or isinstance(numero, bool) or not 1 <= numero <= 20:
        raise ValidationError("Número de aula inválido.")
    if not isinstance(marcacoes, dict) or not marcacoes or len(marcacoes) > 200:
        raise ValidationError("Marcações inválidas.")
    validas = set(Presenca.values)
    if any(v not in validas for v in marcacoes.values()):
        raise ValidationError("Situação de frequência inválida.")

    try:
        ids = {int(k) for k in marcacoes}
    except (ValueError, TypeError) as exc:
        raise ValidationError("Matrícula inválida.") from exc
    marcacoes = {int(k): v for k, v in marcacoes.items()}
    matriculas = {
        m.pk: m
        for m in Matricula.objects.filter(pk__in=ids, turma_id=grade.turma_id).select_for_update()
    }
    # Matrículas de outra turma/escola ou inexistentes: recusa tudo, sem revelar qual.
    if set(matriculas) != ids:
        raise ValidationError("Matrícula não pertence a esta turma.")
    if not all(_vigente_na_data(m, data) for m in matriculas.values()):
        raise ValidationError("Matrícula não vigente na data da aula.")

    aula, _ = Aula.objects.get_or_create(turma_disciplina=grade, data=data, numero=numero)
    antes, depois = {}, {}
    for matricula_id, situacao in marcacoes.items():
        try:
            with transaction.atomic():
                registro, criado = Frequencia.objects.select_for_update().get_or_create(
                    aula=aula, matricula_id=matricula_id, defaults={"situacao": situacao}
                )
        except IntegrityError as exc:  # corrida na criação
            raise ValidationError("Conflito ao gravar; tente novamente.") from exc
        if criado:
            depois[str(matricula_id)] = situacao
        elif registro.situacao != situacao:
            antes[str(matricula_id)] = registro.situacao
            depois[str(matricula_id)] = situacao
            registro.situacao = situacao
            registro.save(update_fields=["situacao", "atualizado_em"])
    if depois:
        registrar(
            "frequencia.registrada",
            "Aula",
            aula.pk,
            usuario=usuario,
            escola_id=grade.turma.escola_id,
            antes=antes or None,
            depois=depois,
            contexto={
                "turma_disciplina_id": grade.pk,
                "data": data.isoformat(),
                "numero": numero,
                **(
                    {"acesso_privilegiado": True}
                    if policies.acesso_privilegiado(usuario, grade.turma.escola)
                    else {}
                ),
            },
            request=request,
        )
    return aula


def frequencia_do_responsavel(usuario, matricula_id, *, de=None, ate=None, request=None):
    """Registros de frequência de uma matrícula, para o responsável com vínculo vigente.

    Fora do vínculo (ou inexistente) = 404. Leitura auditada com ids e perfil, sem nomes.
    Devolve (matrícula, consulta); a consulta vem da mais recente para a mais antiga.
    """
    from apps.responsaveis.policies import estudantes_do_responsavel  # evita ciclo

    try:
        matricula = Matricula.objects.select_related("turma__escola", "estudante").get(
            pk=int(matricula_id), estudante__in=estudantes_do_responsavel(usuario)
        )
    except (Matricula.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    consulta = Frequencia.objects.filter(matricula=matricula).select_related(
        "aula__turma_disciplina__disciplina"
    )
    if de is not None:
        consulta = consulta.filter(aula__data__gte=de)
    if ate is not None:
        consulta = consulta.filter(aula__data__lte=ate)
    registrar(
        "frequencia.consultada",
        "Matricula",
        matricula.pk,
        usuario=usuario,
        escola_id=matricula.turma.escola_id,
        contexto={"perfil": "responsavel", "estudante_id": matricula.estudante_id},
        request=request,
    )
    return matricula, consulta.order_by("-aula__data", "-aula__numero", "pk")


def frequencia_do_aluno(usuario, matricula_id, *, de=None, ate=None, request=None):
    """Registros de frequência da matrícula do próprio aluno. Outra matrícula = 404."""
    from apps.estudantes.policies import estudantes_do_aluno  # evita ciclo

    try:
        matricula = Matricula.objects.select_related("turma__escola", "estudante").get(
            pk=int(matricula_id), estudante__in=estudantes_do_aluno(usuario)
        )
    except (Matricula.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc
    consulta = Frequencia.objects.filter(matricula=matricula).select_related(
        "aula__turma_disciplina__disciplina"
    )
    if de is not None:
        consulta = consulta.filter(aula__data__gte=de)
    if ate is not None:
        consulta = consulta.filter(aula__data__lte=ate)
    registrar(
        "frequencia.consultada",
        "Matricula",
        matricula.pk,
        usuario=usuario,
        escola_id=matricula.turma.escola_id,
        contexto={"perfil": "aluno", "estudante_id": matricula.estudante_id},
        request=request,
    )
    return matricula, consulta.order_by("-aula__data", "-aula__numero", "pk")
