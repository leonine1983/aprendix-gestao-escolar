"""Quem enxerga qual estudante.

Um estudante é visível a quem tem acesso (por vínculo ou superusuário) à escola onde foi
cadastrado OU a uma escola onde tenha matrícula. Fora disso: 404, como nas escolas.
"""

from django.db.models import Q
from django.http import Http404

from apps.instituicoes import policies as acesso

from .models import Estudante


def estudantes_acessiveis(usuario):
    escolas = acesso.escolas_acessiveis(usuario)
    return Estudante.objects.filter(
        Q(escola_cadastro__in=escolas) | Q(matriculas__turma__escola__in=escolas)
    ).distinct()


def obter_estudante(usuario, pk):
    try:
        return estudantes_acessiveis(usuario).get(pk=pk)
    except (Estudante.DoesNotExist, ValueError, TypeError) as exc:
        raise Http404 from exc


def estudantes_do_aluno(usuario):
    """O próprio estudante da conta (no máximo um). Qualquer outro usuário: nenhum."""
    if usuario is None or not usuario.is_authenticated or not usuario.is_active:
        return Estudante.objects.none()
    return Estudante.objects.filter(conta=usuario)
