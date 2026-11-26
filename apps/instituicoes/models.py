from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


class Rede(models.Model):
    """Rede de ensino (municipal, privada, etc.). Fronteira máxima de isolamento."""

    nome = models.CharField(max_length=150, unique=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "rede de ensino"
        verbose_name_plural = "redes de ensino"
        ordering = ("nome",)

    def __str__(self):
        return self.nome


class Escola(models.Model):
    rede = models.ForeignKey(Rede, on_delete=models.PROTECT, related_name="escolas")
    nome = models.CharField(max_length=200)
    codigo_inep = models.CharField("código INEP", max_length=8, blank=True, default="")
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("nome",)
        constraints = [
            models.UniqueConstraint(fields=["rede", "nome"], name="escola_nome_unico_na_rede"),
            models.UniqueConstraint(
                fields=["rede", "codigo_inep"],
                condition=~Q(codigo_inep=""),
                name="escola_inep_unico_na_rede",
            ),
        ]

    def __str__(self):
        return self.nome


class Papel(models.TextChoices):
    ADMIN_REDE = "admin_rede", "Administrador da rede"
    GESTOR = "gestor", "Gestor da escola"
    SECRETARIA = "secretaria", "Secretaria"
    PROFESSOR = "professor", "Professor"
    COORDENADOR = "coordenador", "Coordenador pedagógico"


class VinculoQuerySet(models.QuerySet):
    def vigentes(self, hoje=None):
        hoje = hoje or timezone.localdate()
        return self.filter(
            ativo=True,
            usuario__is_active=True,
            inicio__lte=hoje,
        ).filter(Q(fim__isnull=True) | Q(fim__gte=hoje))


class Vinculo(models.Model):
    """Liga um usuário a uma rede (administrador) ou a uma escola, com papel e período.

    Fonte única de autorização sobre dados escolares. Alunos e responsáveis
    ganham vínculos próprios (por estudante) na Fase 5, não aqui.
    """

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="vinculos"
    )
    papel = models.CharField(max_length=20, choices=Papel.choices)
    rede = models.ForeignKey(Rede, on_delete=models.PROTECT, related_name="vinculos")
    escola = models.ForeignKey(
        Escola, on_delete=models.PROTECT, null=True, blank=True, related_name="vinculos"
    )
    ativo = models.BooleanField(default=True)
    inicio = models.DateField(default=timezone.localdate)
    fim = models.DateField(null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    objects = VinculoQuerySet.as_manager()

    class Meta:
        constraints = [
            # Administrador de rede não tem escola; os demais papéis exigem escola.
            models.CheckConstraint(
                condition=(
                    Q(papel=Papel.ADMIN_REDE, escola__isnull=True)
                    | (~Q(papel=Papel.ADMIN_REDE) & Q(escola__isnull=False))
                ),
                name="vinculo_papel_coerente_com_escopo",
            ),
            models.CheckConstraint(
                condition=Q(fim__isnull=True) | Q(fim__gte=F("inicio")),
                name="vinculo_fim_apos_inicio",
            ),
            # Um vínculo ativo por usuário, papel e escopo (NULL conta como distinto no
            # PostgreSQL, por isso há duas restrições).
            models.UniqueConstraint(
                fields=["usuario", "papel", "escola"],
                condition=Q(ativo=True, escola__isnull=False),
                name="vinculo_ativo_unico_por_escola",
            ),
            models.UniqueConstraint(
                fields=["usuario", "papel", "rede"],
                condition=Q(ativo=True, escola__isnull=True),
                name="vinculo_ativo_unico_por_rede",
            ),
        ]
        indexes = [models.Index(fields=["usuario", "ativo"])]

    def __str__(self):
        escopo = self.escola or self.rede
        return f"{self.usuario} — {self.get_papel_display()} em {escopo}"

    def save(self, *args, **kwargs):
        # Invariante entre tabelas que o banco não expressa: escola da mesma rede.
        self.clean()
        super().save(*args, **kwargs)

    def clean(self):
        super().clean()
        if self.escola_id and self.escola.rede_id != self.rede_id:
            raise ValidationError("A escola não pertence à rede informada.")
