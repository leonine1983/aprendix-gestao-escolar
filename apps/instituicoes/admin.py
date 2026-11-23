from django.contrib import admin

from .models import Escola, Rede, Vinculo


@admin.register(Rede)
class RedeAdmin(admin.ModelAdmin):
    search_fields = ("nome",)


@admin.register(Escola)
class EscolaAdmin(admin.ModelAdmin):
    list_display = ("nome", "rede", "codigo_inep")
    list_filter = ("rede",)
    search_fields = ("nome", "codigo_inep")


@admin.register(Vinculo)
class VinculoAdmin(admin.ModelAdmin):
    list_display = ("usuario", "papel", "rede", "escola", "ativo", "inicio", "fim")
    list_filter = ("papel", "ativo", "rede")
    search_fields = ("usuario__email",)
    autocomplete_fields = ("usuario",)
    raw_id_fields = ("escola",)
