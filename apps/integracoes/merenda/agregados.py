"""Agregados para a Merenda Escolar (PROPOSTA de contrato: a Merenda ainda não tem API).

Só contagens por turno: sem nomes, sem documentos, sem identificadores de estudante.
O Aprendix é a fonte oficial de matrículas; a Merenda só consome o número.
"""

from django.db.models import Count

from apps.estrutura_academica.models import AnoLetivo
from apps.instituicoes import policies
from apps.matriculas.models import Matricula, Situacao


def agregados_da_escola(usuario, escola_id, ano_letivo_id):
    """Estudantes com matrícula ativa por turno. Gestão da escola (ou administração da rede)."""
    escola = policies.obter_escola(usuario, escola_id)
    policies.exigir_papel(usuario, escola, policies.PAPEIS_GESTAO)
    try:
        ano = AnoLetivo.objects.get(pk=ano_letivo_id, rede_id=escola.rede_id)
    except (AnoLetivo.DoesNotExist, ValueError, TypeError):
        from django.http import Http404

        raise Http404 from None
    linhas = (
        Matricula.objects.filter(turma__escola=escola, ano_letivo=ano, situacao=Situacao.ATIVA)
        .values("turma__turno")
        .annotate(total=Count("pk"))
        .order_by("turma__turno")
    )
    return {
        "escola_inep": escola.codigo_inep or None,
        "ano_letivo": ano.ano,
        "turnos": [{"turno": x["turma__turno"], "estudantes": x["total"]} for x in linhas],
    }
