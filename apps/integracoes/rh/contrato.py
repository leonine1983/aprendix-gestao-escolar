"""Contrato de lotação vindo do RH (PROPOSTA: o RH ainda não publica API).

O Aprendix só aceita campos pedagógicos. Qualquer campo fora da lista, em especial dado de
folha ou contrato, derruba a resposta inteira: dado trabalhista não entra aqui (LGPD).
"""

from dataclasses import dataclass
from datetime import date

from apps.integracoes.common.erros import RespostaInvalida

CAMPOS = {"id_externo", "escola_inep", "inicio", "fim", "situacao"}
SITUACOES = {"ativa", "afastada", "encerrada"}


@dataclass(frozen=True)
class Lotacao:
    id_externo: str
    escola_inep: str
    inicio: date
    fim: date | None
    situacao: str


def _data(valor, campo):
    if valor is None:
        return None
    try:
        return date.fromisoformat(valor)
    except (TypeError, ValueError):
        raise RespostaInvalida(f"Campo {campo} inválido.") from None


def validar_lotacao(item):
    if not isinstance(item, dict):
        raise RespostaInvalida("Lotação malformada.")
    extras = set(item) - CAMPOS
    if extras:
        raise RespostaInvalida("Lotação traz campos fora do contrato.")
    id_externo, inep = item.get("id_externo"), item.get("escola_inep")
    for nome, valor in (("id_externo", id_externo), ("escola_inep", inep)):
        if not isinstance(valor, str) or not valor.strip() or len(valor) > 64:
            raise RespostaInvalida(f"Campo {nome} inválido.")
    if item.get("situacao") not in SITUACOES:
        raise RespostaInvalida("Campo situacao inválido.")
    inicio = _data(item.get("inicio"), "inicio")
    fim = _data(item.get("fim"), "fim")
    if inicio is None or (fim is not None and fim < inicio):
        raise RespostaInvalida("Período da lotação inválido.")
    return Lotacao(id_externo.strip(), inep.strip(), inicio, fim, item["situacao"])


def validar_lotacoes(corpo):
    if not isinstance(corpo, dict) or not isinstance(corpo.get("lotacoes"), list):
        raise RespostaInvalida("Resposta do RH fora do contrato.")
    if len(corpo["lotacoes"]) > 5000:
        raise RespostaInvalida("Resposta do RH grande demais.")
    return [validar_lotacao(i) for i in corpo["lotacoes"]]
