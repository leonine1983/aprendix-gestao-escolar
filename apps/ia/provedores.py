"""Provedores de IA. Hoje só existe o simulado: nenhum provedor real foi contratado.

Contrato: o provedor recebe a instrução fixa do sistema e o conteúdo do usuário em campos
SEPARADOS (o conteúdo é dado, nunca instrução) e devolve texto. Provedor real só entra depois
de decisão sobre contrato, base legal e local de processamento (ADR 009).
"""

from dataclasses import dataclass

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


@dataclass(frozen=True)
class Resposta:
    texto: str
    tokens_entrada: int
    tokens_saida: int


class ProvedorSimulado:
    nome = "simulado"

    def gerar(self, instrucao, conteudo):
        texto = (
            "[SIMULAÇÃO — nenhum modelo de IA foi consultado]\n"
            f"Rascunho de exemplo com {len(conteudo.split())} palavras de contexto. "
            "Revise, edite e só então use."
        )
        return Resposta(texto, len(instrucao.split()) + len(conteudo.split()), len(texto.split()))


PROVEDORES = {"simulado": ProvedorSimulado}


def provedor_configurado():
    nome = getattr(settings, "IA_PROVEDOR", "simulado")
    if nome not in PROVEDORES:
        raise ImproperlyConfigured(f"Provedor de IA desconhecido: {nome!r}.")
    return PROVEDORES[nome]()
