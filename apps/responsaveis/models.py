from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q


class Responsavel(models.Model):
    """Pessoa responsável por estudantes. Dados mínimos; a conta de acesso é opcional."""

    rede = models.ForeignKey(
        "instituicoes.Rede", on_delete=models.PROTECT, related_name="responsaveis"
    )
    nome_completo = models.CharField(max_length=200)
    conta = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="responsavel",
    )
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("nome_completo",)

    def __str__(self):
        return self.nome_completo


class Parentesco(models.TextChoices):
    MAE = "mae", "Mãe"
    PAI = "pai", "Pai"
    AVO = "avo", "Avó/Avô"
    TUTOR = "tutor", "Tutor legal"
    OUTRO = "outro", "Outro"


class VinculoResponsavel(models.Model):
    """Autoriza o responsável a acompanhar o estudante, durante um período."""

    estudante = models.ForeignKey(
        "estudantes.Estudante", on_delete=models.PROTECT, related_name="vinculos_responsavel"
    )
    responsavel = models.ForeignKey(Responsavel, on_delete=models.PROTECT, related_name="vinculos")
    parentesco = models.CharField(max_length=10, choices=Parentesco.choices)
    inicio = models.DateField()
    fim = models.DateField(null=True, blank=True)
    motivo_encerramento = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["estudante", "responsavel"],
                condition=Q(fim__isnull=True),
                name="vinculo_responsavel_aberto_unico",
            ),
            models.CheckConstraint(
                condition=Q(fim__isnull=True) | Q(fim__gte=F("inicio")),
                name="vinculo_responsavel_fim_valido",
            ),
        ]

    def __str__(self):
        return f"{self.responsavel_id} -> {self.estudante_id}"

    def save(self, *args, **kwargs):
        if self.estudante.rede_id != self.responsavel.rede_id:
            raise ValidationError("Estudante e responsável devem ser da mesma rede.")
        super().save(*args, **kwargs)
