"""Transporte HTTP para sistemas externos (RH, Merenda).

Garantias, todas testadas: só HTTPS (exceção explícita para laço local em teste), credencial
só no cabeçalho e nunca em log, tempo limite, tentativas limitadas só quando seguro repetir
(GET, ou escrita com chave de idempotência), sem seguir redirecionamentos, resposta com
tamanho máximo e JSON obrigatório, id de requisição em cada chamada.
"""

import logging
import time
import uuid
from urllib.parse import urlsplit

import requests

from .disjuntor import Disjuntor
from .erros import IntegracaoIndisponivel, IntegracaoNaoAutorizada, RespostaInvalida

log = logging.getLogger("aprendix.integracoes")

TAMANHO_MAXIMO = 1_000_000
_REPETIVEIS = {502, 503, 504}


class TransporteHttp:
    def __init__(
        self,
        base_url,
        token,
        *,
        timeout=(3.0, 10.0),
        tentativas=3,
        espera=0.2,
        permitir_http_local=False,
        disjuntor=None,
    ):
        partes = urlsplit(base_url)
        local = partes.hostname in {"127.0.0.1", "localhost", "::1"}
        if partes.scheme != "https" and not (permitir_http_local and local):
            raise ValueError("A integração exige HTTPS.")
        if not token:
            raise ValueError("Credencial de serviço ausente.")
        if not 1 <= tentativas <= 5:
            raise ValueError("Tentativas devem ficar entre 1 e 5.")
        self._base = base_url.rstrip("/")
        self._token = token
        self._timeout = timeout
        self._tentativas = tentativas
        self._espera = espera
        self._disjuntor = disjuntor if disjuntor is not None else Disjuntor()

    def __repr__(self):  # nunca expõe a credencial em log ou traceback
        return f"TransporteHttp({self._base!r})"

    def chamar(self, metodo, caminho, **kw):
        self._disjuntor.antes()
        try:
            resultado = self._chamar(metodo, caminho, **kw)
        except IntegracaoIndisponivel:
            self._disjuntor.falha()
            raise
        except (IntegracaoNaoAutorizada, RespostaInvalida):
            self._disjuntor.neutro()
            raise
        except BaseException:
            self._disjuntor.cancelar_prova()
            raise
        self._disjuntor.sucesso()
        return resultado

    def _chamar(self, metodo, caminho, *, json=None, chave_idempotencia=None, params=None):
        metodo = metodo.upper()
        if metodo not in {"GET", "POST", "PUT"}:
            raise ValueError("Método não permitido na integração.")
        id_requisicao = str(uuid.uuid4())
        cabecalhos = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json",
            "X-Request-Id": id_requisicao,
        }
        if chave_idempotencia:
            cabecalhos["Idempotency-Key"] = str(chave_idempotencia)
        repetivel = metodo == "GET" or bool(chave_idempotencia)
        limite = self._tentativas if repetivel else 1
        for numero in range(1, limite + 1):
            try:
                resposta = requests.request(
                    metodo,
                    self._base + "/" + caminho.lstrip("/"),
                    headers=cabecalhos,
                    json=json,
                    params=params,
                    timeout=self._timeout,
                    allow_redirects=False,
                    stream=True,
                )
            except requests.RequestException as exc:
                log.warning(
                    "integracao falhou req=%s %s %s tentativa=%s erro=%s",
                    id_requisicao, metodo, caminho, numero, type(exc).__name__,
                )  # fmt: skip
                if numero == limite:
                    raise IntegracaoIndisponivel("Serviço externo indisponível.") from None
            else:
                if resposta.status_code in _REPETIVEIS and numero < limite:
                    resposta.close()
                    log.warning(
                        "integracao status=%s req=%s %s tentativa=%s",
                        resposta.status_code, id_requisicao, caminho, numero,
                    )  # fmt: skip
                else:
                    return self._tratar(resposta, id_requisicao, metodo, caminho)
            time.sleep(self._espera * numero)
        raise IntegracaoIndisponivel("Serviço externo indisponível.")  # pragma: no cover

    def _tratar(self, resposta, id_requisicao, metodo, caminho):
        status = resposta.status_code
        log.info("integracao req=%s %s %s status=%s", id_requisicao, metodo, caminho, status)
        try:
            if status in (401, 403):
                raise IntegracaoNaoAutorizada("Credencial recusada pelo serviço externo.")
            if 300 <= status < 400:
                raise RespostaInvalida("Redirecionamento não é aceito.")
            if status >= 500:
                raise IntegracaoIndisponivel("Serviço externo com falha.")
            if status >= 400:
                raise RespostaInvalida(f"Pedido recusado pelo serviço externo ({status}).")
            corpo = resposta.raw.read(TAMANHO_MAXIMO + 1, decode_content=True)
        finally:
            resposta.close()
        if len(corpo) > TAMANHO_MAXIMO:
            raise RespostaInvalida("Resposta grande demais.")
        if status == 204 or not corpo:
            return None
        try:
            import json as _json

            return _json.loads(corpo)
        except ValueError:
            raise RespostaInvalida("Resposta não é JSON.") from None
