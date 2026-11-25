"""Regras de avaliação como funções puras (sem banco, sem signals).

Confirmadas pelo responsável em 24/11/2026:
- média da disciplina = média simples das notas dos períodos COM nota (período sem nota é
  ignorado); aprovação com média >= 5,0;
- recuperação final substitui a média se for maior (nova média = maior dos dois);
- conselho de classe NÃO altera a média: muda só o resultado (com justificativa e papel);
- reprovação por faltas: faltas >= 25% da carga horária anual, por disciplina.

Hipóteses NÃO confirmadas (marcadas no código e em docs): falta justificada não conta;
1 falta = 1 hora-aula da carga horária; faltas prevalecem sobre recuperação e conselho.
Os limites entram como parâmetros para virarem configuração por rede sem mudar o cálculo.
"""

from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

MEDIA_MINIMA = Decimal("5.00")
PERCENTUAL_FALTAS = Decimal("25")
DOIS = Decimal("0.01")


class Resultado(StrEnum):
    SEM_NOTAS = "sem_notas"
    APROVADO = "aprovado"
    APROVADO_RECUPERACAO = "aprovado_recuperacao"
    APROVADO_CONSELHO = "aprovado_conselho"
    ABAIXO_DA_MEDIA = "abaixo_da_media"  # sem recuperação nem conselho: pendente/reprovado
    REPROVADO_RECUPERACAO = "reprovado_recuperacao"
    REPROVADO_FALTAS = "reprovado_faltas"


def arredondar(valor):
    return valor.quantize(DOIS, rounding=ROUND_HALF_UP)


def media_periodos(notas):
    """Média simples das notas não nulas; None se não houver nenhuma."""
    validas = [Decimal(n) for n in notas if n is not None]
    if not validas:
        return None
    return arredondar(sum(validas) / len(validas))


def media_apos_recuperacao(media, recuperacao):
    """Recuperação substitui a média se for maior (média nula + recuperação = recuperação)."""
    if recuperacao is None:
        return media
    if media is None:
        return arredondar(Decimal(recuperacao))
    return max(media, arredondar(Decimal(recuperacao)))


def passou_limite_de_faltas(faltas, carga_horaria, percentual=PERCENTUAL_FALTAS):
    """Sem carga horária informada não há como aplicar a regra: devolve False."""
    if not carga_horaria:
        return False
    return Decimal(faltas) * 100 >= Decimal(carga_horaria) * percentual


def resultado_disciplina(
    notas,
    recuperacao=None,
    conselho=False,
    faltas=0,
    carga_horaria=None,
    media_minima=MEDIA_MINIMA,
):
    """Devolve (média_final, resultado). Ordem: faltas > nota/recuperação > conselho."""
    media = media_periodos(notas)
    if passou_limite_de_faltas(faltas, carga_horaria):
        return media_apos_recuperacao(media, recuperacao), Resultado.REPROVADO_FALTAS
    if media is None and recuperacao is None:
        return None, Resultado.SEM_NOTAS
    if media is not None and media >= media_minima:
        return media, Resultado.APROVADO
    final = media_apos_recuperacao(media, recuperacao)
    if recuperacao is not None and final >= media_minima:
        return final, Resultado.APROVADO_RECUPERACAO
    if conselho:
        return final, Resultado.APROVADO_CONSELHO
    if recuperacao is not None:
        return final, Resultado.REPROVADO_RECUPERACAO
    return final, Resultado.ABAIXO_DA_MEDIA
