"""Seleção do que cada pessoa pode ver no painel. Só leitura; a autorização é das políticas."""

from apps.avaliacao.configuracao import configuracao_da_rede
from apps.estrutura_academica.models import Turma, TurmaDisciplina
from apps.estudantes.policies import estudantes_do_aluno
from apps.instituicoes import policies
from apps.instituicoes.models import Papel
from apps.matriculas.models import Matricula, Situacao
from apps.responsaveis.policies import estudantes_do_responsavel


def _coordenador_com_chave(usuario, escola, papeis=None):
    """Coordenador pedagógico só entra no lançamento se a rede ligou a chave."""
    papeis = policies.papeis_na_escola(usuario, escola) if papeis is None else papeis
    return (
        Papel.COORDENADOR in papeis and configuracao_da_rede(escola.rede_id).coordenador_pode_lancar
    )


def _filtro_da_equipe(usuario, turmas):
    """Devolve `ok(turma)`: o usuário lê a turma como equipe? Consultas por escola/lote, não
    por turma (sem N+1). Administração, professor de alguma disciplina ou coordenador com chave.
    """
    do_professor = set(
        TurmaDisciplina.objects.filter(
            professor=usuario, turma_id__in=[t.pk for t in turmas]
        ).values_list("turma_id", flat=True)
    )
    papeis = policies.papeis_por_escola(usuario, {t.escola_id: t.escola for t in turmas}.values())
    coordenacao = {}

    def ok(turma):
        eid = turma.escola_id
        if papeis[eid] & policies.PAPEIS_SECRETARIA or turma.pk in do_professor:
            return True
        if eid not in coordenacao:
            coordenacao[eid] = _coordenador_com_chave(usuario, turma.escola, papeis[eid])
        return coordenacao[eid]

    return ok


def turmas_da_equipe(usuario):
    """Turmas que o usuário lê: administração, professor de alguma disciplina ou coordenador
    (este só com a chave da rede que lhe permite lançar)."""
    turmas = list(
        Turma.objects.filter(escola__in=policies.escolas_acessiveis(usuario))
        .select_related("escola", "ano_letivo")
        .order_by("escola__nome", "nome")
    )
    ok = _filtro_da_equipe(usuario, turmas)
    return [t for t in turmas if ok(t)]


def turma_da_equipe(usuario, turma):
    """A mesma regra de `turmas_da_equipe`, para uma turma só."""
    return _filtro_da_equipe(usuario, [turma])(turma)


def redes_administradas(usuario):
    """Redes em que o usuário tem vínculo vigente de administrador da rede."""
    return [
        v.rede
        for v in policies.vinculos_vigentes(usuario)
        .filter(papel=Papel.ADMIN_REDE)
        .select_related("rede")
        .order_by("rede__nome")
    ]


def escolas_com_indicadores(usuario):
    """Escolas cujos indicadores o usuário pode ver (gestão e coordenação)."""
    from apps.indicadores.services import PAPEIS_QUE_VEEM

    escolas = list(policies.escolas_acessiveis(usuario).select_related("rede").order_by("nome"))
    papeis = policies.papeis_por_escola(usuario, escolas)
    return [e for e in escolas if papeis[e.pk] & PAPEIS_QUE_VEEM]


def escolas_com_ia(usuario):
    """Escolas em que a IA está ligada (chave global e da rede) e o usuário tem papel de uso."""
    from django.conf import settings

    from apps.ia.models import ConfiguracaoIA
    from apps.ia.services import PAPEIS_DE_PLANEJAMENTO

    if not getattr(settings, "IA_HABILITADA", False):
        return []
    redes = set(ConfiguracaoIA.objects.filter(habilitada=True).values_list("rede_id", flat=True))
    escolas = [
        e for e in policies.escolas_acessiveis(usuario).order_by("nome") if e.rede_id in redes
    ]
    papeis = policies.papeis_por_escola(usuario, escolas)
    return [e for e in escolas if papeis[e.pk] & PAPEIS_DE_PLANEJAMENTO]


def matriculas_do_aluno(usuario):
    return list(
        Matricula.objects.filter(
            estudante__in=estudantes_do_aluno(usuario), situacao=Situacao.ATIVA
        )
        .select_related("estudante", "turma__escola")
        .order_by("-ano_letivo__ano", "pk")
    )


def matriculas_do_responsavel(usuario):
    return list(
        Matricula.objects.filter(
            estudante__in=estudantes_do_responsavel(usuario), situacao=Situacao.ATIVA
        )
        .select_related("estudante", "turma__escola")
        .order_by("estudante__nome_completo")
    )


def recebe_comunicados(usuario):
    """Conta de aluno ou de responsável com estudante vinculado (vê a caixa de comunicados)."""
    from apps.comunicados.services import estudantes_da_conta

    return bool(estudantes_da_conta(usuario))
