from django.db import models
from django.db.models import Q


class Aula(models.Model):
    """Uma aula dada: disciplina da grade, data e número da aula no dia."""

    turma_disciplina = models.ForeignKey(
        "estrutura_academica.TurmaDisciplina", on_delete=models.PROTECT, related_name="aulas"
    )
    data = models.DateField()
    numero = models.PositiveSmallIntegerField(default=1)

    class Meta:
        ordering = ("data", "numero")
        constraints = [
            models.UniqueConstraint(
                fields=["turma_disciplina", "data", "numero"], name="aula_unica_por_data_e_numero"
            ),
            models.CheckConstraint(condition=Q(numero__gte=1), name="aula_numero_positivo"),
        ]

    def __str__(self):
        return f"{self.turma_disciplina} {self.data} #{self.numero}"


class Presenca(models.TextChoices):
    PRESENTE = "presente", "Presente"
    FALTA = "falta", "Falta"
    JUSTIFICADA = "justificada", "Falta justificada"


class Frequencia(models.Model):
    aula = models.ForeignKey(Aula, on_delete=models.PROTECT, related_name="registros")
    matricula = models.ForeignKey(
        "matriculas.Matricula", on_delete=models.PROTECT, related_name="frequencias"
    )
    situacao = models.CharField(max_length=12, choices=Presenca.choices)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["aula", "matricula"], name="frequencia_unica_na_aula"),
        ]

    def __str__(self):
        return f"{self.aula} {self.matricula_id} {self.situacao}"
