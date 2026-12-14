from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class Comunicado(models.Model):
    """Aviso da escola (todos) ou de uma turma, em texto puro. O texto atual espelha a última
    versão; o histórico completo fica em `ComunicadoVersao` (imutável)."""

    escola = models.ForeignKey(
        "instituicoes.Escola", on_delete=models.PROTECT, related_name="comunicados"
    )
    turma = models.ForeignKey(
        "estrutura_academica.Turma",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="comunicados",
    )
    autor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="comunicados_escritos"
    )
    titulo = models.CharField(max_length=120)
    corpo = models.TextField(max_length=5000)
    versao = models.PositiveIntegerField(default=1)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)
    arquivado_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-criado_em", "-pk")
        indexes = [
            models.Index(fields=["escola", "-criado_em"]),
            models.Index(fields=["turma", "-criado_em"]),
        ]

    def __str__(self):
        return f"Comunicado {self.pk}"

    def clean(self):
        if self.turma_id and self.turma.escola_id != self.escola_id:
            raise ValidationError("A turma não pertence à escola do comunicado.")


class ComunicadoVersao(models.Model):
    """Histórico: cada criação/edição gera uma linha que nunca muda nem é apagada."""

    comunicado = models.ForeignKey(Comunicado, on_delete=models.PROTECT, related_name="versoes")
    numero = models.PositiveIntegerField()
    titulo = models.CharField(max_length=120)
    corpo = models.TextField(max_length=5000)
    editado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("numero",)
        constraints = [
            models.UniqueConstraint(fields=["comunicado", "numero"], name="comunicado_versao_unica")
        ]

    def __str__(self):
        return f"Comunicado {self.comunicado_id} v{self.numero}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Versões de comunicado não podem ser alteradas.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Versões de comunicado não podem ser apagadas.")


class LeituraComunicado(models.Model):
    """Confirmação de leitura por conta (aluno ou responsável), com a versão que foi lida."""

    comunicado = models.ForeignKey(Comunicado, on_delete=models.PROTECT, related_name="leituras")
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    versao = models.PositiveIntegerField()
    lido_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["comunicado", "usuario"], name="leitura_unica")
        ]

    def __str__(self):
        return f"Leitura do comunicado {self.comunicado_id}"
