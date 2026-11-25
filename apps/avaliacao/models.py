from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q


class Nota(models.Model):
    """Nota de uma matrícula numa disciplina da turma em um período (0 a 10)."""

    matricula = models.ForeignKey(
        "matriculas.Matricula", on_delete=models.PROTECT, related_name="notas"
    )
    turma_disciplina = models.ForeignKey(
        "estrutura_academica.TurmaDisciplina", on_delete=models.PROTECT, related_name="notas"
    )
    periodo = models.ForeignKey(
        "estrutura_academica.PeriodoLetivo", on_delete=models.PROTECT, related_name="notas"
    )
    valor = models.DecimalField(max_digits=4, decimal_places=2)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["matricula", "turma_disciplina", "periodo"], name="nota_unica_no_periodo"
            ),
            models.CheckConstraint(
                condition=Q(valor__gte=0) & Q(valor__lte=10), name="nota_entre_0_e_10"
            ),
        ]

    def __str__(self):
        return f"{self.matricula_id} {self.turma_disciplina_id} {self.periodo_id}: {self.valor}"

    def save(self, *args, **kwargs):
        _validar_vinculo(self.matricula, self.turma_disciplina)
        if self.periodo.ano_letivo_id != self.turma_disciplina.turma.ano_letivo_id:
            raise ValidationError("O período deve ser do ano letivo da turma.")
        super().save(*args, **kwargs)


def _validar_vinculo(matricula, turma_disciplina):
    if matricula.turma_id != turma_disciplina.turma_id:
        raise ValidationError("A matrícula não pertence à turma desta disciplina.")


class NotaRecuperacao(models.Model):
    """Nota da recuperação final de uma matrícula numa disciplina (0 a 10)."""

    matricula = models.ForeignKey(
        "matriculas.Matricula", on_delete=models.PROTECT, related_name="recuperacoes"
    )
    turma_disciplina = models.ForeignKey(
        "estrutura_academica.TurmaDisciplina", on_delete=models.PROTECT, related_name="recuperacoes"
    )
    valor = models.DecimalField(max_digits=4, decimal_places=2)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["matricula", "turma_disciplina"], name="recuperacao_unica"
            ),
            models.CheckConstraint(
                condition=Q(valor__gte=0) & Q(valor__lte=10), name="recuperacao_entre_0_e_10"
            ),
        ]

    def __str__(self):
        return f"{self.matricula_id} {self.turma_disciplina_id}: {self.valor}"

    def save(self, *args, **kwargs):
        _validar_vinculo(self.matricula, self.turma_disciplina)
        super().save(*args, **kwargs)


class DecisaoConselho(models.Model):
    """Aprovação pelo conselho de classe: muda o resultado, nunca a média."""

    matricula = models.ForeignKey(
        "matriculas.Matricula", on_delete=models.PROTECT, related_name="decisoes_conselho"
    )
    turma_disciplina = models.ForeignKey(
        "estrutura_academica.TurmaDisciplina", on_delete=models.PROTECT, related_name="decisoes"
    )
    justificativa = models.CharField(max_length=500)
    decidido_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="decisoes_conselho"
    )
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["matricula", "turma_disciplina"], name="decisao_conselho_unica"
            ),
        ]

    def __str__(self):
        return f"{self.matricula_id} {self.turma_disciplina_id}"

    def save(self, *args, **kwargs):
        _validar_vinculo(self.matricula, self.turma_disciplina)
        super().save(*args, **kwargs)
