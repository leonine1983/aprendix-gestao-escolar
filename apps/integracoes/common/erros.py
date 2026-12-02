class ErroIntegracao(Exception):
    """Base. As mensagens nunca carregam credencial, corpo de requisição nem dado pessoal."""


class IntegracaoIndisponivel(ErroIntegracao):
    """Rede, tempo esgotado ou 5xx depois das tentativas. O núcleo acadêmico segue funcionando."""


class IntegracaoNaoAutorizada(ErroIntegracao):
    """O serviço externo recusou nossa credencial (401/403): rotacionar, não repetir."""


class RespostaInvalida(ErroIntegracao):
    """Resposta fora do contrato (tipo, campo desconhecido, campo proibido, tamanho)."""
