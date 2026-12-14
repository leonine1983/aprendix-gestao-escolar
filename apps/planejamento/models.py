from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class Estado(models.TextChoices):
    RASCUNHO = "rascunho", "Rascunho"
    PUBLICADO = "publicado", "Publicado"


class PlanoDeAula(models.Model):
    """Plano de uma aula de uma disciplina de uma turma. O texto atual espelha a última versão;
    o histórico fica em `PlanoVersao` (imutável). Rascunho só o autor vê."""

    grade = models.ForeignKey(
        "estrutura_academica.TurmaDisciplina", on_delete=models.PROTECT, related_name="planos"
    )
    autor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="planos_de_aula"
    )
    data = models.DateField()
    tema = models.CharField(max_length=120)
    objetivos = models.TextField(max_length=2000)
    atividades = models.TextField(max_length=3000)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.RASCUNHO)
    versao = models.PositiveIntegerField(default=1)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-data", "-pk")
        indexes = [models.Index(fields=["grade", "-data"])]

    def __str__(self):
        return f"Plano {self.pk}"


class PlanoVersao(models.Model):
    plano = models.ForeignKey(PlanoDeAula, on_delete=models.PROTECT, related_name="versoes")
    numero = models.PositiveIntegerField()
    data = models.DateField()
    tema = models.CharField(max_length=120)
    objetivos = models.TextField(max_length=2000)
    atividades = models.TextField(max_length=3000)
    editado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("numero",)
        constraints = [
            models.UniqueConstraint(fields=["plano", "numero"], name="plano_versao_unica")
        ]

    def __str__(self):
        return f"Plano {self.plano_id} v{self.numero}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Versões de plano não podem ser alteradas.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("Versões de plano não podem ser apagadas.")
