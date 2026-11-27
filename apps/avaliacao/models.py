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


class ConfiguracaoAvaliacao(models.Model):
    """Chaves de avaliação da rede (uma por rede). Sem registro, valem os padrões."""

    rede = models.OneToOneField(
        "instituicoes.Rede", on_delete=models.PROTECT, related_name="config_avaliacao"
    )
    coordenador_pode_lancar = models.BooleanField(default=False)
    escola_pode_personalizar = models.BooleanField(default=False)
    dependencia_habilitada = models.BooleanField(default=False)
    dependencia_max_disciplinas = models.PositiveSmallIntegerField(null=True, blank=True)
    parecer_visivel_ao_responsavel = models.BooleanField(default=False)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(dependencia_habilitada=False)
                | (
                    Q(dependencia_max_disciplinas__isnull=False)
                    & Q(dependencia_max_disciplinas__gte=1)
                    & Q(dependencia_max_disciplinas__lte=20)
                ),
                name="dependencia_limite_valido",
            ),
        ]

    def __str__(self):
        return f"configuração de avaliação da rede {self.rede_id}"


class TipoEscala(models.TextChoices):
    CONCEITO = "conceito", "Conceitos"
    HABILIDADE = "habilidade", "Habilidades"


class EscalaAvaliativa(models.Model):
    """Escala de conceitos ou de níveis de habilidade, definida por rede."""

    rede = models.ForeignKey(
        "instituicoes.Rede", on_delete=models.PROTECT, related_name="escalas_avaliativas"
    )
    nome = models.CharField(max_length=60)
    tipo = models.CharField(max_length=12, choices=TipoEscala.choices)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["rede", "nome"], name="escala_nome_unico_na_rede"),
        ]

    def __str__(self):
        return self.nome


class NivelEscala(models.Model):
    escala = models.ForeignKey(EscalaAvaliativa, on_delete=models.CASCADE, related_name="niveis")
    ordem = models.PositiveSmallIntegerField()
    sigla = models.CharField(max_length=10)
    descricao = models.CharField(max_length=100)

    class Meta:
        ordering = ("ordem",)
        constraints = [
            models.UniqueConstraint(fields=["escala", "ordem"], name="nivel_ordem_unica"),
            models.UniqueConstraint(fields=["escala", "sigla"], name="nivel_sigla_unica"),
        ]

    def __str__(self):
        return f"{self.sigla} - {self.descricao}"


class Modalidade(models.TextChoices):
    NOTA_NUMERICA = "nota_numerica", "Nota numérica"
    CONCEITO = "conceito", "Conceitos"
    PARECER = "parecer", "Parecer descritivo"
    HABILIDADES = "habilidades", "Habilidades"


class EstadoModelo(models.TextChoices):
    RASCUNHO = "rascunho", "Rascunho"
    PUBLICADO = "publicado", "Publicado"
    SUBSTITUIDO = "substituido", "Substituído por versão nova"


class ModeloAvaliacao(models.Model):
    """Modelo de avaliação por escopo; imutável depois de publicado (muda-se por nova versão).

    Escopo: rede inteira (escola vazia) ou uma escola; opcionalmente uma etapa e/ou uma
    disciplina. Precedência na escolha: disciplina > etapa > escola > rede.
    """

    rede = models.ForeignKey(
        "instituicoes.Rede", on_delete=models.PROTECT, related_name="modelos_avaliacao"
    )
    escola = models.ForeignKey(
        "instituicoes.Escola",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="modelos_avaliacao",
    )
    ano_letivo = models.ForeignKey(
        "estrutura_academica.AnoLetivo", on_delete=models.PROTECT, related_name="modelos_avaliacao"
    )
    etapa = models.ForeignKey(
        "estrutura_academica.Etapa",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="modelos_avaliacao",
    )
    disciplina = models.ForeignKey(
        "estrutura_academica.Disciplina",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="modelos_avaliacao",
    )
    nome = models.CharField(max_length=80)
    versao = models.PositiveIntegerField()
    modalidade = models.CharField(max_length=14, choices=Modalidade.choices)
    pontuacao_total = models.DecimalField(max_digits=5, decimal_places=2, default=10)
    escala = models.ForeignKey(
        EscalaAvaliativa,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="modelos",
    )
    estado = models.CharField(
        max_length=12, choices=EstadoModelo.choices, default=EstadoModelo.RASCUNHO
    )
    criado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    criado_em = models.DateTimeField(auto_now_add=True)
    publicado_em = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(pontuacao_total__gt=0), name="modelo_pontuacao_positiva"
            ),
            models.CheckConstraint(
                condition=Q(modalidade__in=["conceito", "habilidades"], escala__isnull=False)
                | Q(modalidade__in=["nota_numerica", "parecer"], escala__isnull=True),
                name="modelo_escala_conforme_modalidade",
            ),
            models.UniqueConstraint(
                fields=["ano_letivo", "escola", "etapa", "disciplina", "versao"],
                nulls_distinct=False,
                name="modelo_versao_unica_no_escopo",
            ),
        ]

    def __str__(self):
        return f"{self.nome} v{self.versao}"

    def save(self, *args, **kwargs):
        self.clean()
        if self.pk:
            antigo = type(self).objects.filter(pk=self.pk).values_list("estado", flat=True).first()
            if antigo and antigo != EstadoModelo.RASCUNHO:
                raise ValidationError(
                    "Modelo publicado não pode ser alterado; crie uma nova versão."
                )
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.estado != EstadoModelo.RASCUNHO:
            raise ValidationError("Modelo publicado não pode ser excluído.")
        return super().delete(*args, **kwargs)

    def clean(self):
        rede = self.rede_id
        for obj in (self.escola, self.ano_letivo, self.etapa, self.disciplina, self.escala):
            if obj is not None and obj.rede_id != rede:
                raise ValidationError("Todos os itens do modelo devem ser da mesma rede.")


class CriterioAvaliacao(models.Model):
    modelo = models.ForeignKey(ModeloAvaliacao, on_delete=models.CASCADE, related_name="criterios")
    ordem = models.PositiveSmallIntegerField()
    nome = models.CharField(max_length=60)
    pontuacao_maxima = models.DecimalField(max_digits=5, decimal_places=2)

    class Meta:
        ordering = ("ordem",)
        constraints = [
            models.UniqueConstraint(fields=["modelo", "ordem"], name="criterio_ordem_unica"),
            models.UniqueConstraint(fields=["modelo", "nome"], name="criterio_nome_unico"),
            models.CheckConstraint(
                condition=Q(pontuacao_maxima__gt=0), name="criterio_pontuacao_positiva"
            ),
        ]

    def __str__(self):
        return f"{self.nome} ({self.pontuacao_maxima})"

    def save(self, *args, **kwargs):
        if self.modelo.estado != EstadoModelo.RASCUNHO:
            raise ValidationError("Critérios de modelo publicado não podem ser alterados.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.modelo.estado != EstadoModelo.RASCUNHO:
            raise ValidationError("Critérios de modelo publicado não podem ser excluídos.")
        return super().delete(*args, **kwargs)


class Avaliacao(models.Model):
    """Atividade avaliativa dentro de um critério, numa disciplina da turma e período.

    Guarda o critério (e, por ele, a versão do modelo) usado: mudar de versão depois
    nunca altera avaliações já criadas.
    """

    turma_disciplina = models.ForeignKey(
        "estrutura_academica.TurmaDisciplina",
        on_delete=models.PROTECT,
        related_name="avaliacoes",
    )
    periodo = models.ForeignKey(
        "estrutura_academica.PeriodoLetivo", on_delete=models.PROTECT, related_name="avaliacoes"
    )
    criterio = models.ForeignKey(
        CriterioAvaliacao, on_delete=models.PROTECT, related_name="avaliacoes"
    )
    descricao = models.CharField(max_length=120)
    pontuacao_maxima = models.DecimalField(max_digits=5, decimal_places=2)
    criado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(pontuacao_maxima__gt=0), name="avaliacao_pontuacao_positiva"
            ),
        ]

    def __str__(self):
        return f"{self.descricao} ({self.pontuacao_maxima})"

    def save(self, *args, **kwargs):
        if self.periodo.ano_letivo_id != self.turma_disciplina.turma.ano_letivo_id:
            raise ValidationError("O período deve ser do ano letivo da turma.")
        if self.criterio.modelo.estado == EstadoModelo.RASCUNHO:
            raise ValidationError("O critério precisa ser de um modelo publicado.")
        super().save(*args, **kwargs)


class NotaAvaliacao(models.Model):
    """Pontos de uma matrícula numa avaliação (de 0 até a pontuação da avaliação)."""

    avaliacao = models.ForeignKey(Avaliacao, on_delete=models.PROTECT, related_name="notas")
    matricula = models.ForeignKey(
        "matriculas.Matricula", on_delete=models.PROTECT, related_name="notas_avaliacao"
    )
    valor = models.DecimalField(max_digits=5, decimal_places=2)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["avaliacao", "matricula"], name="nota_avaliacao_unica"),
            models.CheckConstraint(condition=Q(valor__gte=0), name="nota_avaliacao_nao_negativa"),
        ]

    def __str__(self):
        return f"{self.avaliacao_id} {self.matricula_id}: {self.valor}"

    def save(self, *args, **kwargs):
        if self.matricula.turma_id != self.avaliacao.turma_disciplina.turma_id:
            raise ValidationError("A matrícula não pertence à turma desta avaliação.")
        if self.valor > self.avaliacao.pontuacao_maxima:
            raise ValidationError("A nota excede a pontuação da avaliação.")
        super().save(*args, **kwargs)


class RegraResultado(models.Model):
    """Regra de cálculo do resultado de um modelo; imutável junto com ele (ao publicar).

    As fórmulas são enumeradas e testadas no código; não há expressões livres.
    """

    modelo = models.OneToOneField(ModeloAvaliacao, on_delete=models.CASCADE, related_name="regra")
    formula = models.CharField(max_length=10, default="simples")
    pesos = models.JSONField(default=list, blank=True)
    media_minima = models.DecimalField(max_digits=4, decimal_places=2, default=5)
    recuperacao = models.CharField(max_length=20, default="substitui_se_maior")
    percentual_faltas = models.DecimalField(max_digits=5, decimal_places=2, default=25)
    conselho_permitido = models.BooleanField(default=True)
    permite_dependencia = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(media_minima__gt=0) & Q(media_minima__lte=10),
                name="regra_media_minima_valida",
            ),
            models.CheckConstraint(
                condition=Q(percentual_faltas__gt=0) & Q(percentual_faltas__lte=100),
                name="regra_percentual_faltas_valido",
            ),
            models.CheckConstraint(
                condition=Q(formula__in=["simples", "ponderada", "maior"]),
                name="regra_formula_conhecida",
            ),
            models.CheckConstraint(
                condition=Q(recuperacao__in=["nenhuma", "substitui_se_maior", "media_das_duas"]),
                name="regra_recuperacao_conhecida",
            ),
        ]

    def __str__(self):
        return f"regra do modelo {self.modelo_id}"

    def save(self, *args, **kwargs):
        if self.modelo.estado != EstadoModelo.RASCUNHO:
            raise ValidationError("A regra de modelo publicado não pode ser alterada.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.modelo.estado != EstadoModelo.RASCUNHO:
            raise ValidationError("A regra de modelo publicado não pode ser excluída.")
        return super().delete(*args, **kwargs)


class EstadoFechamento(models.TextChoices):
    ABERTO = "aberto", "Aberto"
    FECHADO = "fechado", "Fechado"


class FechamentoPeriodo(models.Model):
    """Estado do período numa turma. Sem registro = aberto. Fechado = sem lançamentos."""

    turma = models.ForeignKey(
        "estrutura_academica.Turma", on_delete=models.PROTECT, related_name="fechamentos"
    )
    periodo = models.ForeignKey(
        "estrutura_academica.PeriodoLetivo", on_delete=models.PROTECT, related_name="fechamentos"
    )
    estado = models.CharField(
        max_length=10, choices=EstadoFechamento.choices, default=EstadoFechamento.FECHADO
    )
    atualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["turma", "periodo"], name="fechamento_unico"),
            models.CheckConstraint(
                condition=Q(estado__in=["aberto", "fechado"]), name="fechamento_estado_valido"
            ),
        ]

    def __str__(self):
        return f"{self.turma_id} {self.periodo_id}: {self.estado}"

    def save(self, *args, **kwargs):
        if self.periodo.ano_letivo_id != self.turma.ano_letivo_id:
            raise ValidationError("O período deve ser do ano letivo da turma.")
        super().save(*args, **kwargs)


class SituacaoFinal(models.TextChoices):
    APROVADO = "aprovado", "Aprovado"
    APROVADO_CONSELHO = "aprovado_conselho", "Aprovado pelo conselho"
    APROVADO_DEPENDENCIA = "aprovado_dependencia", "Aprovado com dependência"
    REPROVADO = "reprovado", "Reprovado"
    TRANSFERIDO = "transferido", "Transferido"
    EVADIDO = "evadido", "Evadido"


class ResultadoFinal(models.Model):
    """Resultado do ano de uma matrícula, gravado no fechamento do ano da turma.

    Só se cria pelo serviço de fechamento; só sai pela reabertura (auditada). Guarda a
    explicação e o resultado por disciplina (com a versão do modelo usada).
    """

    matricula = models.OneToOneField(
        "matriculas.Matricula", on_delete=models.PROTECT, related_name="resultado_final"
    )
    turma = models.ForeignKey(
        "estrutura_academica.Turma", on_delete=models.PROTECT, related_name="resultados_finais"
    )
    situacao = models.CharField(max_length=20, choices=SituacaoFinal.choices)
    disciplinas = models.JSONField(default=dict)
    explicacao = models.JSONField(default=list)
    fechado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    fechado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    situacao__in=[
                        "aprovado",
                        "aprovado_conselho",
                        "aprovado_dependencia",
                        "reprovado",
                        "transferido",
                        "evadido",
                    ]
                ),
                name="resultado_final_situacao_valida",
            ),
        ]

    def __str__(self):
        return f"{self.matricula_id}: {self.situacao}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValidationError("Resultado final não pode ser alterado; reabra o ano.")
        if self.matricula.turma_id != self.turma_id:
            raise ValidationError("A matrícula não pertence à turma do resultado.")
        super().save(*args, **kwargs)


class CampoExperiencia(models.TextChoices):
    """Campos de experiências da Educação Infantil (BNCC)."""

    EU_OUTRO_NOS = "eu_outro_nos", "O eu, o outro e o nós"
    CORPO = "corpo_gestos_movimentos", "Corpo, gestos e movimentos"
    TRACOS = "tracos_sons_cores_formas", "Traços, sons, cores e formas"
    ESCUTA = "escuta_fala_pensamento_imaginacao", "Escuta, fala, pensamento e imaginação"
    ESPACOS = (
        "espacos_tempos_quantidades",
        "Espaços, tempos, quantidades, relações e transformações",
    )


class ParecerDescritivo(models.Model):
    """Parecer descritivo de uma matrícula no período (geral da turma ou de uma disciplina)."""

    matricula = models.ForeignKey(
        "matriculas.Matricula", on_delete=models.PROTECT, related_name="pareceres"
    )
    periodo = models.ForeignKey(
        "estrutura_academica.PeriodoLetivo", on_delete=models.PROTECT, related_name="pareceres"
    )
    turma_disciplina = models.ForeignKey(
        "estrutura_academica.TurmaDisciplina",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="pareceres",
    )
    texto = models.TextField(max_length=4000)
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["matricula", "periodo", "turma_disciplina"],
                nulls_distinct=False,
                name="parecer_unico",
            ),
        ]

    def __str__(self):
        return f"parecer {self.matricula_id}/{self.periodo_id}"

    def save(self, *args, **kwargs):
        if self.periodo.ano_letivo_id != self.matricula.turma.ano_letivo_id:
            raise ValidationError("O período deve ser do ano letivo da turma.")
        if self.turma_disciplina_id and self.turma_disciplina.turma_id != self.matricula.turma_id:
            raise ValidationError("A disciplina não pertence à turma da matrícula.")
        super().save(*args, **kwargs)


class RegistroDesenvolvimento(models.Model):
    """Registro por campo de experiências (Educação Infantil), por matrícula e período."""

    matricula = models.ForeignKey(
        "matriculas.Matricula", on_delete=models.PROTECT, related_name="desenvolvimento"
    )
    periodo = models.ForeignKey(
        "estrutura_academica.PeriodoLetivo",
        on_delete=models.PROTECT,
        related_name="desenvolvimento",
    )
    campo = models.CharField(max_length=40, choices=CampoExperiencia.choices)
    texto = models.TextField(max_length=2000)
    autor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["matricula", "periodo", "campo"], name="desenvolvimento_unico"
            ),
        ]

    def __str__(self):
        return f"{self.campo} {self.matricula_id}/{self.periodo_id}"

    def save(self, *args, **kwargs):
        if self.periodo.ano_letivo_id != self.matricula.turma.ano_letivo_id:
            raise ValidationError("O período deve ser do ano letivo da turma.")
        super().save(*args, **kwargs)


class ConceitoLancado(models.Model):
    """Nível de escala (conceito ou habilidade) de uma matrícula numa disciplina e período.

    `descritor` fica vazio nos modelos de conceito e é a habilidade avaliada nos de habilidades.
    """

    matricula = models.ForeignKey(
        "matriculas.Matricula", on_delete=models.PROTECT, related_name="conceitos"
    )
    turma_disciplina = models.ForeignKey(
        "estrutura_academica.TurmaDisciplina", on_delete=models.PROTECT, related_name="conceitos"
    )
    periodo = models.ForeignKey(
        "estrutura_academica.PeriodoLetivo", on_delete=models.PROTECT, related_name="conceitos"
    )
    descritor = models.CharField(max_length=120, blank=True, default="")
    nivel = models.ForeignKey(NivelEscala, on_delete=models.PROTECT, related_name="lancamentos")
    modelo = models.ForeignKey(ModeloAvaliacao, on_delete=models.PROTECT, related_name="+")
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["matricula", "turma_disciplina", "periodo", "descritor"],
                name="conceito_unico",
            ),
        ]

    def __str__(self):
        return f"conceito {self.matricula_id}/{self.turma_disciplina_id}/{self.periodo_id}"

    def save(self, *args, **kwargs):
        if self.matricula.turma_id != self.turma_disciplina.turma_id:
            raise ValidationError("A matrícula não pertence à turma da disciplina.")
        if self.periodo.ano_letivo_id != self.matricula.turma.ano_letivo_id:
            raise ValidationError("O período deve ser do ano letivo da turma.")
        if self.nivel.escala_id != self.modelo.escala_id:
            raise ValidationError("O nível não pertence à escala do modelo.")
        super().save(*args, **kwargs)
