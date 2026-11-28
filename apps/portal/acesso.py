"""Seleção do que cada pessoa pode ver no painel. Só leitura; a autorização é das políticas."""

from apps.estrutura_academica.models import Turma
from apps.instituicoes import policies
from apps.instituicoes.models import Papel
from apps.matriculas.models import Matricula, Situacao
from apps.responsaveis.policies import estudantes_do_responsavel


def turmas_da_equipe(usuario):
    """Turmas que o usuário lê: administração da escola ou professor de alguma disciplina."""
    turmas = Turma.objects.filter(escola__in=policies.escolas_acessiveis(usuario)).select_related(
        "escola", "ano_letivo"
    )
    return [
        t
        for t in turmas.order_by("escola__nome", "nome")
        if policies.papeis_na_escola(usuario, t.escola) & policies.PAPEIS_SECRETARIA
        or t.grade.filter(professor=usuario).exists()
    ]


def redes_administradas(usuario):
    """Redes em que o usuário tem vínculo vigente de administrador da rede."""
    return [
        v.rede
        for v in policies.vinculos_vigentes(usuario)
        .filter(papel=Papel.ADMIN_REDE)
        .select_related("rede")
        .order_by("rede__nome")
    ]


def matriculas_do_responsavel(usuario):
    return list(
        Matricula.objects.filter(
            estudante__in=estudantes_do_responsavel(usuario), situacao=Situacao.ATIVA
        )
        .select_related("estudante", "turma__escola")
        .order_by("estudante__nome_completo")
    )
