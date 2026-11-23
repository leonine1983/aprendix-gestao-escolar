from django.contrib import admin

from .models import RegistroAuditoria


@admin.register(RegistroAuditoria)
class RegistroAuditoriaAdmin(admin.ModelAdmin):
    """Somente leitura: nem superusuário altera ou apaga a trilha."""

    list_display = ("criado_em", "acao", "entidade", "entidade_id", "usuario_email", "escola_id")
    list_filter = ("acao", "entidade")
    search_fields = ("usuario_email", "entidade_id")
    date_hierarchy = "criado_em"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
