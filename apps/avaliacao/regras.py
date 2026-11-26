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

from dataclasses import dataclass, field, replace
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


class Formula(StrEnum):
    SIMPLES = "simples"
    PONDERADA = "ponderada"
    MAIOR = "maior"


class ModoRecuperacao(StrEnum):
    NENHUMA = "nenhuma"
    SUBSTITUI_SE_MAIOR = "substitui_se_maior"
    MEDIA_DAS_DUAS = "media_das_duas"


FORMULAS = tuple(f.value for f in Formula)
MODOS_RECUPERACAO = tuple(m.value for m in ModoRecuperacao)


@dataclass(frozen=True)
class Parametros:
    """Parâmetros de uma regra de resultado. O padrão são as regras confirmadas em 24/11/2026."""

    formula: str = Formula.SIMPLES
    pesos: tuple = ()
    media_minima: Decimal = MEDIA_MINIMA
    recuperacao: str = ModoRecuperacao.SUBSTITUI_SE_MAIOR
    percentual_faltas: Decimal = PERCENTUAL_FALTAS
    conselho_permitido: bool = True
    permite_dependencia: bool = True


PADRAO = Parametros()


@dataclass
class Calculo:
    media_periodos: Decimal | None
    media_final: Decimal | None
    resultado: str
    passos: list = field(default_factory=list)


def arredondar(valor):
    return valor.quantize(DOIS, rounding=ROUND_HALF_UP)


def _par(item, posicao):
    """Aceita nota solta (ordem = posição) ou (ordem, nota)."""
    if isinstance(item, tuple):
        return item
    return posicao, item


def media_periodos(notas, formula=Formula.SIMPLES, pesos=()):
    """Média das notas dos períodos COM nota; None se não houver nenhuma.

    `notas`: lista de notas (ordem = posição) ou de (ordem do período, nota).
    """
    validas = [
        (ordem, Decimal(n))
        for ordem, n in (_par(x, i) for i, x in enumerate(notas, start=1))
        if n is not None
    ]
    if not validas:
        return None
    if formula == Formula.SIMPLES:
        return arredondar(sum(n for _, n in validas) / len(validas))
    if formula == Formula.MAIOR:
        return arredondar(max(n for _, n in validas))
    if formula == Formula.PONDERADA:
        if any(ordem < 1 or ordem > len(pesos) for ordem, _ in validas):
            raise ValueError("Os pesos não cobrem todos os períodos com nota.")
        total = sum(Decimal(pesos[ordem - 1]) for ordem, _ in validas)
        soma = sum(n * Decimal(pesos[ordem - 1]) for ordem, n in validas)
        return arredondar(soma / total)
    raise ValueError("Fórmula desconhecida.")


def media_apos_recuperacao(media, recuperacao, modo=ModoRecuperacao.SUBSTITUI_SE_MAIOR):
    """Aplica a recuperação final conforme o modo."""
    if recuperacao is None or modo == ModoRecuperacao.NENHUMA:
        return media
    rec = arredondar(Decimal(recuperacao))
    if media is None:
        return rec
    if modo == ModoRecuperacao.MEDIA_DAS_DUAS:
        return arredondar((media + rec) / 2)
    return max(media, rec)


def passou_limite_de_faltas(faltas, carga_horaria, percentual=PERCENTUAL_FALTAS):
    """Sem carga horária informada não há como aplicar a regra: devolve False."""
    if not carga_horaria:
        return False
    return Decimal(faltas) * 100 >= Decimal(carga_horaria) * percentual


def avaliar_disciplina(
    notas, recuperacao=None, conselho=False, faltas=0, carga_horaria=None, parametros=PADRAO
):
    """Calcula média e resultado da disciplina com a lista de passos (explicação).

    Ordem: faltas > nota/recuperação > conselho (hipótese: faltas prevalecem).
    """
    p = parametros
    media = media_periodos(notas, p.formula, p.pesos)
    passos = [
        {"passo": "media_periodos", "formula": str(p.formula), "media": _txt(media)},
    ]
    rec_efetiva = recuperacao if p.recuperacao != ModoRecuperacao.NENHUMA else None
    if passou_limite_de_faltas(faltas, carga_horaria, p.percentual_faltas):
        final = media_apos_recuperacao(media, recuperacao, p.recuperacao)
        passos.append(
            {
                "passo": "faltas",
                "faltas": faltas,
                "carga_horaria": carga_horaria,
                "limite_percentual": str(p.percentual_faltas),
                "reprovado": True,
            }
        )
        return Calculo(media, final, Resultado.REPROVADO_FALTAS, passos)
    if media is None and rec_efetiva is None:
        passos.append({"passo": "sem_notas"})
        return Calculo(None, None, Resultado.SEM_NOTAS, passos)
    if media is not None and media >= p.media_minima:
        passos.append({"passo": "media_minima", "minima": str(p.media_minima), "aprovado": True})
        return Calculo(media, media, Resultado.APROVADO, passos)
    final = media_apos_recuperacao(media, recuperacao, p.recuperacao)
    if recuperacao is not None:
        passos.append(
            {
                "passo": "recuperacao",
                "modo": str(p.recuperacao),
                "nota": _txt(arredondar(Decimal(recuperacao))),
                "media_final": _txt(final),
            }
        )
    if rec_efetiva is not None and final >= p.media_minima:
        return Calculo(media, final, Resultado.APROVADO_RECUPERACAO, passos)
    if conselho and p.conselho_permitido:
        passos.append({"passo": "conselho", "aprovado": True})
        return Calculo(media, final, Resultado.APROVADO_CONSELHO, passos)
    resultado = (
        Resultado.REPROVADO_RECUPERACAO if rec_efetiva is not None else Resultado.ABAIXO_DA_MEDIA
    )
    passos.append({"passo": "media_minima", "minima": str(p.media_minima), "aprovado": False})
    return Calculo(media, final, resultado, passos)


def _txt(valor):
    return None if valor is None else str(valor)


def resultado_disciplina(
    notas,
    recuperacao=None,
    conselho=False,
    faltas=0,
    carga_horaria=None,
    media_minima=MEDIA_MINIMA,
):
    """Compatibilidade: devolve (média_final, resultado) com os parâmetros padrão."""
    c = avaliar_disciplina(
        notas,
        recuperacao,
        conselho,
        faltas,
        carga_horaria,
        replace(PADRAO, media_minima=media_minima),
    )
    return c.media_final, c.resultado


REPROVADAS = frozenset(
    {Resultado.ABAIXO_DA_MEDIA, Resultado.REPROVADO_RECUPERACAO, Resultado.REPROVADO_FALTAS}
)


class SituacaoAno(StrEnum):
    INCOMPLETO = "incompleto"
    APROVADO = "aprovado"
    APROVADO_CONSELHO = "aprovado_conselho"
    APROVADO_DEPENDENCIA = "aprovado_dependencia"
    REPROVADO = "reprovado"


def resultado_do_ano(disciplinas, dependencia_habilitada=False, max_dependencias=0):
    """Resultado do ano a partir de [(resultado, permite_dependencia)] por disciplina.

    Hipóteses (não confirmadas): reprovação por faltas não admite dependência; disciplina
    sem notas deixa o ano INCOMPLETO (não se conclui o ano com lançamento pendente).
    """
    resultados = [r for r, _ in disciplinas]
    if not resultados or Resultado.SEM_NOTAS in resultados:
        return SituacaoAno.INCOMPLETO, [{"passo": "ano_incompleto"}]
    reprovadas = [(r, ok) for r, ok in disciplinas if r in REPROVADAS]
    if not reprovadas:
        if Resultado.APROVADO_CONSELHO in resultados:
            return SituacaoAno.APROVADO_CONSELHO, [{"passo": "ano", "por_conselho": True}]
        return SituacaoAno.APROVADO, [{"passo": "ano", "reprovadas": 0}]
    passos = [{"passo": "ano", "reprovadas": len(reprovadas)}]
    cabe = (
        dependencia_habilitada
        and len(reprovadas) <= max_dependencias
        and all(ok and r != Resultado.REPROVADO_FALTAS for r, ok in reprovadas)
    )
    passos.append(
        {
            "passo": "dependencia",
            "habilitada": dependencia_habilitada,
            "maximo": max_dependencias,
            "aplicada": cabe,
        }
    )
    return (SituacaoAno.APROVADO_DEPENDENCIA if cabe else SituacaoAno.REPROVADO), passos
