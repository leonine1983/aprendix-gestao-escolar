from collections import OrderedDict

from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response


class Paginacao(PageNumberPagination):
    """Toda lista é paginada. Consultas devem vir ordenadas (resultado estável)."""

    page_size = 20
    max_page_size = 100
    page_size_query_param = "tamanho"
    page_query_param = "pagina"

    def get_paginated_response(self, dados):
        return Response(
            OrderedDict(
                total=self.page.paginator.count,
                pagina=self.page.number,
                tamanho=self.get_page_size(self.request),
                proxima=self.get_next_link(),
                anterior=self.get_previous_link(),
                resultados=dados,
            )
        )

    def get_paginated_response_schema(self, schema):
        return {
            "type": "object",
            "required": ["total", "pagina", "tamanho", "resultados"],
            "properties": {
                "total": {"type": "integer", "example": 57},
                "pagina": {"type": "integer", "example": 1},
                "tamanho": {"type": "integer", "example": 20},
                "proxima": {"type": "string", "format": "uri", "nullable": True},
                "anterior": {"type": "string", "format": "uri", "nullable": True},
                "resultados": schema,
            },
        }
