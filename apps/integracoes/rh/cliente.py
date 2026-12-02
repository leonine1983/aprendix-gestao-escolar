"""Cliente do RH. A fonte oficial de lotação é o RH; aqui só se lê, nunca se escreve."""

from .contrato import validar_lotacoes


class ClienteRH:
    def __init__(self, transporte):
        self._t = transporte

    def lotacoes(self, escola_inep):
        corpo = self._t.chamar("GET", "/v1/lotacoes", params={"escola_inep": escola_inep})
        return validar_lotacoes(corpo)


class MockRH:
    """Substituto para testes e desenvolvimento (enquanto o RH não tem API)."""

    def __init__(self, resposta=None, erro=None):
        self._resposta, self._erro, self.chamadas = resposta or {"lotacoes": []}, erro, []

    def lotacoes(self, escola_inep):
        self.chamadas.append(escola_inep)
        if self._erro:
            raise self._erro
        return validar_lotacoes(self._resposta)
