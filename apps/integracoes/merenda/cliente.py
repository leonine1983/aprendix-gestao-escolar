"""Cliente da Merenda: envia agregados com chave de idempotência (reenvio não duplica)."""

import hashlib
import json

from apps.integracoes.common.erros import RespostaInvalida

CAMPOS_ENVIO = {"escola_inep", "ano_letivo", "turnos"}


def _validar_envio(dados):
    if set(dados) != CAMPOS_ENVIO:
        raise RespostaInvalida("Agregado fora do contrato.")
    if not dados["escola_inep"]:
        raise RespostaInvalida("Escola sem código INEP: não há como identificá-la na Merenda.")
    for t in dados["turnos"]:
        if set(t) != {"turno", "estudantes"} or not isinstance(t["estudantes"], int):
            raise RespostaInvalida("Agregado fora do contrato.")


def chave_idempotencia(dados):
    """Mesmo conteúdo = mesma chave: reenviar após falha não duplica na Merenda."""
    canonico = json.dumps(dados, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonico.encode()).hexdigest()


class ClienteMerenda:
    def __init__(self, transporte):
        self._t = transporte

    def enviar_agregados(self, dados):
        _validar_envio(dados)
        return self._t.chamar(
            "PUT",
            "/v1/estudantes-por-turno",
            json=dados,
            chave_idempotencia=chave_idempotencia(dados),
        )


class MockMerenda:
    def __init__(self, erro=None):
        self._erro, self.recebidos = erro, {}

    def enviar_agregados(self, dados):
        _validar_envio(dados)
        if self._erro:
            raise self._erro
        self.recebidos[chave_idempotencia(dados)] = dados  # mesma chave: sobrescreve
        return {"status": "ok"}
