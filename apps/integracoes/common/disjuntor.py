"""Disjuntor (circuit breaker) para sistemas externos.

Depois de `limite` falhas de indisponibilidade seguidas o circuito abre: por `espera` segundos
as chamadas falham na hora, sem tocar a rede, para o núcleo acadêmico não ficar preso
esperando um serviço fora do ar. Passado o prazo, UMA chamada de prova passa (meio-aberto):
se der certo o circuito fecha; se falhar, reabre por mais `espera`. Só indisponibilidade conta:
recusa de credencial ou resposta inválida não abrem o circuito.
Estado por processo, de propósito: não usa o Redis (é curto e cada processo protege a si
mesmo; limite documentado em docs/PRODUCAO.md).
"""

import threading
import time

from .erros import IntegracaoIndisponivel


class Disjuntor:
    def __init__(self, limite=5, espera=30.0, relogio=time.monotonic):
        if limite < 1 or espera <= 0:
            raise ValueError("Limite e espera do disjuntor devem ser positivos.")
        self._limite, self._espera, self._relogio = limite, espera, relogio
        self._falhas = 0
        self._aberto_ate = None  # None: fechado
        self._prova_em_curso = False
        self._trava = threading.Lock()

    @property
    def aberto(self):
        with self._trava:
            return self._aberto_ate is not None

    def antes(self):
        """Chamar antes de cada requisição. Levanta se o circuito estiver aberto."""
        with self._trava:
            if self._aberto_ate is None:
                return
            if self._relogio() < self._aberto_ate or self._prova_em_curso:
                raise IntegracaoIndisponivel("Serviço externo temporariamente suspenso.")
            self._prova_em_curso = True  # meio-aberto: só uma chamada de prova

    def sucesso(self):
        with self._trava:
            self._falhas, self._aberto_ate, self._prova_em_curso = 0, None, False

    def falha(self):
        with self._trava:
            self._falhas += 1
            self._prova_em_curso = False
            if self._falhas >= self._limite or self._aberto_ate is not None:
                self._aberto_ate = self._relogio() + self._espera

    def neutro(self):
        """O serviço respondeu (4xx, corpo inválido): está de pé, a sequência de falhas zera."""
        self.sucesso()

    def cancelar_prova(self):
        """Erro local antes de falar com o serviço: libera a prova sem julgar o serviço."""
        with self._trava:
            self._prova_em_curso = False
