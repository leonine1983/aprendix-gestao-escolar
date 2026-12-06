"""Seleção do que cada pessoa pode ver no painel. Só leitura; a autorização é das políticas."""

from django.core.exceptions import PermissionDenied

from apps.avaliacao.configuracao import configuracao_da_rede
from apps.estrutura_academica.models import Turma
from apps.instituicoes import policies
from apps.instituicoes.models import Papel
from apps.matriculas.models import Matricula, Situacao
from apps.responsaveis.policies import estudantes_do_responsavel


def _coordenador_com_chave(usuario, escola):
    """Coordenador pedagógico só entra no lançamento se a rede ligou a chave."""
    return (
        Papel.COORDENADOR in policies.papeis_na_escola(usuario, escola)
        and configuracao_da_rede(escola.rede_id).coordenador_pode_lancar
    )


def turmas_da_equipe(usuario):
    """Turmas que o usuário lê: administração, professor de alguma disciplina ou coordenador
    (este só com a chave da rede que lhe permite lançar)."""
    turmas = Turma.objects.filter(escola__in=policies.escolas_acessiveis(usuario)).select_related(
        "escola", "ano_letivo"
    )
    return [
        t
        for t in turmas.order_by("escola__nome", "nome")
        if policies.papeis_na_escola(usuario, t.escola) & policies.PAPEIS_SECRETARIA
        or t.grade.filter(professor=usuario).exists()
        or _coordenador_com_chave(usuario, t.escola)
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


def escolas_com_indicadores(usuario):
    """Escolas cujos indicadores o usuário pode ver (gestão e coordenação)."""
    from apps.indicadores.services import PAPEIS_QUE_VEEM

    return [
        e
        for e in policies.escolas_acessiveis(usuario).select_related("rede").order_by("nome")
        if policies.papeis_na_escola(usuario, e) & PAPEIS_QUE_VEEM
    ]


def escolas_com_ia(usuario):
    """Escolas em que a IA está ligada e o usuário tem papel de uso."""
    from apps.ia.services import situacao_da_ia

    saida = []
    for e in policies.escolas_acessiveis(usuario).order_by("nome"):
        try:
            _, habilitada, _ = situacao_da_ia(usuario, e.pk)
        except PermissionDenied:
            continue
        if habilitada:
            saida.append(e)
    return saida


def matriculas_do_responsavel(usuario):
    return list(
        Matricula.objects.filter(
            estudante__in=estudantes_do_responsavel(usuario), situacao=Situacao.ATIVA
        )
        .select_related("estudante", "turma__escola")
        .order_by("estudante__nome_completo")
    )
