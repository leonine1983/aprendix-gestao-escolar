from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q


class AnoLetivo(models.Model):
    rede = models.ForeignKey(
        "instituicoes.Rede", on_delete=models.PROTECT, related_name="anos_letivos"
    )
    ano = models.PositiveSmallIntegerField()
    inicio = models.DateField()
    fim = models.DateField()

    class Meta:
        ordering = ("-ano",)
        constraints = [
            models.UniqueConstraint(fields=["rede", "ano"], name="ano_letivo_unico_na_rede"),
            models.CheckConstraint(
                condition=Q(fim__gt=F("inicio")), name="ano_letivo_fim_apos_inicio"
            ),
        ]

    def __str__(self):
        return str(self.ano)


class Etapa(models.Model):
    """Etapa de ensino (ex.: 1º ano do fundamental). Definida por rede."""

    rede = models.ForeignKey("instituicoes.Rede", on_delete=models.PROTECT, related_name="etapas")
    nome = models.CharField(max_length=80)

    class Meta:
        ordering = ("nome",)
        constraints = [
            models.UniqueConstraint(fields=["rede", "nome"], name="etapa_nome_unico_na_rede"),
        ]

    def __str__(self):
        return self.nome


class Turno(models.TextChoices):
    MATUTINO = "matutino", "Matutino"
    VESPERTINO = "vespertino", "Vespertino"
    NOTURNO = "noturno", "Noturno"
    INTEGRAL = "integral", "Integral"


class Turma(models.Model):
    escola = models.ForeignKey(
        "instituicoes.Escola", on_delete=models.PROTECT, related_name="turmas"
    )
    ano_letivo = models.ForeignKey(AnoLetivo, on_delete=models.PROTECT, related_name="turmas")
    etapa = models.ForeignKey(Etapa, on_delete=models.PROTECT, related_name="turmas")
    nome = models.CharField(max_length=30)
    turno = models.CharField(max_length=12, choices=Turno.choices)
    vagas = models.PositiveSmallIntegerField()
    encerrada = models.BooleanField(default=False)

    class Meta:
        ordering = ("nome",)
        constraints = [
            models.UniqueConstraint(
                fields=["escola", "ano_letivo", "nome", "turno"], name="turma_unica_na_escola_ano"
            ),
            models.CheckConstraint(condition=Q(vagas__gt=0), name="turma_vagas_positivas"),
        ]

    def __str__(self):
        return f"{self.nome} ({self.get_turno_display()}) {self.ano_letivo}"

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)

    def clean(self):
        # Escola, ano letivo e etapa precisam ser da mesma rede.
        if self.escola_id and self.ano_letivo_id and self.etapa_id:
            rede = self.escola.rede_id
            if self.ano_letivo.rede_id != rede or self.etapa.rede_id != rede:
                raise ValidationError("Escola, ano letivo e etapa devem ser da mesma rede.")
