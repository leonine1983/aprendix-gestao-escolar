from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class Estudante(models.Model):
    """Dados mínimos do estudante (minimização, LGPD). Dados de criança/adolescente."""

    rede = models.ForeignKey(
        "instituicoes.Rede", on_delete=models.PROTECT, related_name="estudantes"
    )
    escola_cadastro = models.ForeignKey(
        "instituicoes.Escola", on_delete=models.PROTECT, related_name="estudantes_cadastrados"
    )
    nome_completo = models.CharField(max_length=200)
    data_nascimento = models.DateField()
    conta = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="estudante",
        help_text="Conta de acesso do próprio estudante (opcional).",
    )
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("nome_completo",)
        constraints = [
            models.UniqueConstraint(
                fields=["rede", "nome_completo", "data_nascimento"],
                name="estudante_unico_na_rede",
            ),
        ]

    def __str__(self):
        return self.nome_completo

    def save(self, *args, **kwargs):
        if self.escola_cadastro.rede_id != self.rede_id:
            raise ValidationError("A escola de cadastro deve ser da mesma rede do estudante.")
        super().save(*args, **kwargs)
