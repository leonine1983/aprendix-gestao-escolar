from django.conf import settings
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


class Disciplina(models.Model):
    rede = models.ForeignKey(
        "instituicoes.Rede", on_delete=models.PROTECT, related_name="disciplinas"
    )
    nome = models.CharField(max_length=100)

    class Meta:
        ordering = ("nome",)
        constraints = [
            models.UniqueConstraint(fields=["rede", "nome"], name="disciplina_nome_unico_na_rede"),
        ]

    def __str__(self):
        return self.nome


class TurmaDisciplina(models.Model):
    """Grade: uma disciplina numa turma, com o professor responsável (se já atribuído)."""

    turma = models.ForeignKey(Turma, on_delete=models.PROTECT, related_name="grade")
    disciplina = models.ForeignKey(Disciplina, on_delete=models.PROTECT, related_name="grades")
    professor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="aulas_atribuidas",
    )
    carga_horaria_anual = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        ordering = ("disciplina__nome",)
        constraints = [
            models.UniqueConstraint(
                fields=["turma", "disciplina"], name="disciplina_unica_na_turma"
            ),
        ]

    def __str__(self):
        return f"{self.disciplina} — {self.turma}"

    def save(self, *args, **kwargs):
        if self.disciplina.rede_id != self.turma.escola.rede_id:
            raise ValidationError("Disciplina e turma devem ser da mesma rede.")
        super().save(*args, **kwargs)


class TipoEvento(models.TextChoices):
    FERIADO = "feriado", "Feriado"
    RECESSO = "recesso", "Recesso / dia sem aula"
    SABADO_LETIVO = "sabado_letivo", "Dia letivo extra (ex.: sábado)"


class EventoCalendario(models.Model):
    """Exceção ao calendário padrão (segunda a sexta letivas).

    Sem escola = vale para toda a rede; com escola = só para ela. Um dia letivo extra
    reabre um fim de semana (ou um feriado) para aulas.
    """

    rede = models.ForeignKey(
        "instituicoes.Rede", on_delete=models.PROTECT, related_name="eventos_calendario"
    )
    escola = models.ForeignKey(
        "instituicoes.Escola",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="eventos_calendario",
    )
    data = models.DateField()
    tipo = models.CharField(max_length=15, choices=TipoEvento.choices)
    descricao = models.CharField(max_length=150, blank=True, default="")

    class Meta:
        ordering = ("data",)
        constraints = [
            models.UniqueConstraint(
                fields=["rede", "escola", "data", "tipo"],
                condition=Q(escola__isnull=False),
                name="evento_unico_por_escola",
            ),
            models.UniqueConstraint(
                fields=["rede", "data", "tipo"],
                condition=Q(escola__isnull=True),
                name="evento_unico_na_rede",
            ),
        ]

    def __str__(self):
        return f"{self.data} {self.get_tipo_display()}"

    def save(self, *args, **kwargs):
        if self.escola_id and self.escola.rede_id != self.rede_id:
            raise ValidationError("A escola do evento deve ser da mesma rede.")
        super().save(*args, **kwargs)


class PeriodoLetivo(models.Model):
    """Divisão do ano letivo em que as notas são lançadas (bimestre, trimestre, etc.).

    A quantidade e os nomes são configuráveis por ano letivo (decisão pendente do
    responsável: o sistema antigo usava trimestres).
    """

    ano_letivo = models.ForeignKey(AnoLetivo, on_delete=models.PROTECT, related_name="periodos")
    ordem = models.PositiveSmallIntegerField()
    nome = models.CharField(max_length=40)
    inicio = models.DateField()
    fim = models.DateField()
    # Datas operacionais (opcionais). A aplicação delas (bloqueio após o prazo, fechamento)
    # chega nas etapas seguintes; aqui são apenas configuradas e validadas.
    prazo_lancamento = models.DateField(null=True, blank=True)
    recuperacao_inicio = models.DateField(null=True, blank=True)
    recuperacao_fim = models.DateField(null=True, blank=True)
    fechamento_previsto = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ("ano_letivo", "ordem")
        constraints = [
            models.UniqueConstraint(fields=["ano_letivo", "ordem"], name="periodo_ordem_unica"),
            models.CheckConstraint(
                condition=Q(fim__gt=F("inicio")), name="periodo_fim_apos_inicio"
            ),
            models.CheckConstraint(condition=Q(ordem__gte=1), name="periodo_ordem_positiva"),
            models.CheckConstraint(
                condition=(
                    Q(recuperacao_inicio__isnull=True, recuperacao_fim__isnull=True)
                    | Q(
                        recuperacao_inicio__isnull=False,
                        recuperacao_fim__isnull=False,
                        recuperacao_fim__gte=F("recuperacao_inicio"),
                    )
                ),
                name="periodo_recuperacao_coerente",
            ),
            models.CheckConstraint(
                condition=Q(prazo_lancamento__isnull=True) | Q(prazo_lancamento__gte=F("inicio")),
                name="periodo_prazo_apos_inicio",
            ),
        ]

    def __str__(self):
        return f"{self.nome} {self.ano_letivo}"

    def save(self, *args, **kwargs):
        ano = self.ano_letivo
        if not (ano.inicio <= self.inicio and self.fim <= ano.fim):
            raise ValidationError("O período deve estar dentro do ano letivo.")
        super().save(*args, **kwargs)
