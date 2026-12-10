"""Logs estruturados (JSON, uma linha por evento) com identificador de requisição.

Regras de privacidade: o log de acesso NUNCA registra query string, corpo, cabeçalhos,
cookies, e-mail ou nome; só método, caminho, status, duração, id da requisição e id numérico do
usuário. Mensagens de aplicação não devem conter dados pessoais (regra de código, não
garantida por este módulo). Traceback de exceção é registrado como texto (pode citar a
mensagem da exceção): restringir o acesso aos logs.
"""

import contextvars
import json
import logging
import re
import time
import uuid

REQUEST_ID = contextvars.ContextVar("request_id", default="-")
ID_VALIDO = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
CABECALHO = "X-Request-ID"
logger_acesso = logging.getLogger("aprendix.acesso")


class FiltroRequestId(logging.Filter):
    def filter(self, record):
        record.request_id = REQUEST_ID.get()
        return True


class FormatadorJson(logging.Formatter):
    def format(self, record):
        dados = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"),
            "nivel": record.levelname,
            "logger": record.name,
            "mensagem": record.getMessage(),
            "request_id": getattr(record, "request_id", "-"),
        }
        for chave in ("metodo", "caminho", "status", "duracao_ms", "usuario_id"):
            if hasattr(record, chave):
                dados[chave] = getattr(record, chave)
        if record.exc_info:
            dados["excecao"] = record.exc_info[0].__name__
            dados["traceback"] = self.formatException(record.exc_info)
        # json.dumps escapa quebras de linha: não há injeção de linhas falsas no log
        return json.dumps(dados, ensure_ascii=False)


class RequestIdMiddleware:
    """Primeiro da cadeia: define o id, devolve no cabeçalho e registra o acesso."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        recebido = request.META.get("HTTP_X_REQUEST_ID", "")
        rid = recebido if ID_VALIDO.fullmatch(recebido) else uuid.uuid4().hex
        token = REQUEST_ID.set(rid)
        inicio = time.perf_counter()
        status = 500
        try:
            resposta = self.get_response(request)
            status = resposta.status_code
            resposta[CABECALHO] = rid
            return resposta
        finally:
            usuario = getattr(request, "user", None)
            logger_acesso.info(
                "acesso",
                extra={
                    "metodo": request.method,
                    "caminho": request.path,
                    "status": status,
                    "duracao_ms": round((time.perf_counter() - inicio) * 1000, 1),
                    "usuario_id": usuario.pk
                    if getattr(usuario, "is_authenticated", False)
                    else None,
                },
            )
            REQUEST_ID.reset(token)
