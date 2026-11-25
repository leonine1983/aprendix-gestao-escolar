from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q


class Situacao(models.TextChoices):
    ATIVA = "ativa", "Ativa"
    TRANSFERIDA = "transferida", "Transferida"
    CANCELADA = "cancelada", "Cancelada"
    CONCLUIDA = "concluida", "Concluída"


class Matricula(models.Model):
    """Vínculo do estudante com uma turma. Uma única situação (não vários booleanos).

    Regra de negócio protegida no banco: no máximo UMA matrícula ativa por estudante e
    ano letivo. `ano_letivo` é copiado da turma para permitir essa restrição.
    """

    estudante = models.ForeignKey(
        "estudantes.Estudante", on_delete=models.PROTECT, related_name="matriculas"
    )
    turma = models.ForeignKey(
        "estrutura_academica.Turma", on_delete=models.PROTECT, related_name="matriculas"
    )
    ano_letivo = models.ForeignKey(
        "estrutura_academica.AnoLetivo", on_delete=models.PROTECT, related_name="matriculas"
    )
    situacao = models.CharField(max_length=12, choices=Situacao.choices, default=Situacao.ATIVA)
    data_inicio = models.DateField()
    data_fim = models.DateField(null=True, blank=True)
    motivo_encerramento = models.CharField(max_length=300, blank=True, default="")
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("estudante__nome_completo",)
        constraints = [
            models.UniqueConstraint(
                fields=["estudante", "ano_letivo"],
                condition=Q(situacao="ativa"),
                name="uma_matricula_ativa_por_estudante_e_ano",
            ),
            models.CheckConstraint(
                condition=(Q(situacao="ativa", data_fim__isnull=True))
                | (~Q(situacao="ativa") & Q(data_fim__isnull=False)),
                name="matricula_fim_conforme_situacao",
            ),
            models.CheckConstraint(
                condition=Q(data_fim__isnull=True) | Q(data_fim__gte=F("data_inicio")),
                name="matricula_fim_nao_antes_do_inicio",
            ),
        ]

    def __str__(self):
        return f"{self.estudante} — {self.turma} ({self.get_situacao_display()})"

    def save(self, *args, **kwargs):
        self.ano_letivo_id = self.turma.ano_letivo_id
        if self.estudante.rede_id != self.turma.escola.rede_id:
            raise ValidationError("Estudante e turma devem ser da mesma rede.")
        super().save(*args, **kwargs)
