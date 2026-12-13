"""Provedores de IA: o simulado (padrão) e o Gemini (API REST do Google).

Contrato: o provedor recebe a instrução fixa do sistema e o conteúdo do usuário em campos
SEPARADOS (o conteúdo é dado, nunca instrução) e devolve texto. Falha de qualquer tipo vira
`ProvedorErro` SEM o corpo da resposta nem a chave (o serviço trata e mostra mensagem genérica).
A chamada só acontece no backend; a chave vem só do ambiente (ADR 009 e ADR 011).
"""

import json
from dataclasses import dataclass

import requests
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


class ProvedorErro(Exception):
    """Falha do provedor. A mensagem é fixa: nunca inclui conteúdo, resposta ou chave."""


class ProvedorGemini:
    """Gemini via REST (`models/{modelo}:generateContent`), chave no cabeçalho `x-goog-api-key`.

    Sem repetição automática: cada tentativa gasta cota e o usuário pode tentar de novo.
    """

    nome = "gemini"
    URL = "https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent"
    TEMPO_LIMITE = (3.05, 30)  # conexão, leitura (s)
    MAXIMO_RESPOSTA_BYTES = 1_000_000
    MAXIMO_TOKENS_SAIDA = 1500

    def __init__(self, chave, modelo, sessao=None):
        if not chave or not modelo:
            raise ImproperlyConfigured("Gemini exige GEMINI_API_KEY e GEMINI_MODELO.")
        self._chave = chave
        self._modelo = modelo
        self._sessao = sessao or requests

    def gerar(self, instrucao, conteudo):
        corpo = {
            "systemInstruction": {"parts": [{"text": instrucao}]},
            "contents": [{"role": "user", "parts": [{"text": conteudo}]}],
            "generationConfig": {
                "maxOutputTokens": self.MAXIMO_TOKENS_SAIDA,
                "temperature": 0.4,
            },
        }
        try:
            r = self._sessao.post(
                self.URL.format(modelo=self._modelo),
                json=corpo,
                headers={"x-goog-api-key": self._chave},
                timeout=self.TEMPO_LIMITE,
            )
            if r.status_code != 200 or len(r.content) > self.MAXIMO_RESPOSTA_BYTES:
                raise ProvedorErro("resposta inesperada")
            dados = r.json()
            if dados.get("promptFeedback", {}).get("blockReason"):
                raise ProvedorErro("pedido bloqueado")
            candidato = dados["candidates"][0]
            texto = "".join(p.get("text", "") for p in candidato["content"]["parts"])
            uso = dados.get("usageMetadata", {})
            return Resposta(
                texto,
                int(uso.get("promptTokenCount", 0)),
                int(uso.get("candidatesTokenCount", 0)),
            )
        except ProvedorErro:
            raise
        except (
            requests.RequestException,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
            json.JSONDecodeError,
        ):
            raise ProvedorErro("falha na chamada") from None


PROVEDORES = {"simulado": ProvedorSimulado, "gemini": ProvedorGemini}


def provedor_configurado():
    nome = getattr(settings, "IA_PROVEDOR", "simulado")
    if nome not in PROVEDORES:
        raise ImproperlyConfigured(f"Provedor de IA desconhecido: {nome!r}.")
    if nome == "gemini":
        return ProvedorGemini(
            getattr(settings, "GEMINI_API_KEY", ""), getattr(settings, "GEMINI_MODELO", "")
        )
    return PROVEDORES[nome]()
