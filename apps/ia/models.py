from django.conf import settings
from django.db import models


class ConfiguracaoIA(models.Model):
    """Chave por rede: a IA nasce desligada e só o administrador da rede liga."""

    rede = models.OneToOneField(
        "instituicoes.Rede", on_delete=models.PROTECT, related_name="configuracao_ia"
    )
    habilitada = models.BooleanField(default=False)
    limite_diario_por_usuario = models.PositiveSmallIntegerField(default=20)
    atualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    atualizado_em = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"IA da rede {self.rede_id}"


class ConfiguracaoPlataformaIA(models.Model):
    """Configuração global da IA, editada no painel da plataforma (uma única linha, pk=1).

    A chave da API fica CIFRADA (Fernet, chave mestra do ambiente) e nunca volta para a tela.
    Sem linha, vale o que estiver nas variáveis de ambiente (comportamento anterior).
    """

    habilitada = models.BooleanField(default=False)
    provedor = models.CharField(max_length=30, default="simulado")
    modelo = models.CharField(max_length=80, blank=True, default="")
    plano = models.CharField(max_length=10, blank=True, default="")  # gratuito | pago
    aceita_gratuito = models.BooleanField(default=False)
    chave_cifrada = models.TextField(blank=True, default="", editable=False)
    chave_final = models.CharField(max_length=4, blank=True, default="", editable=False)
    atualizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(pk=1), name="ia_plataforma_linha_unica"),
        ]

    def __str__(self):
        return "Configuração da plataforma de IA"

    def __repr__(self):  # nunca expõe o segredo, nem cifrado
        return f"<ConfiguracaoPlataformaIA provedor={self.provedor} habilitada={self.habilitada}>"


class Tipo(models.TextChoices):
    PLANEJAMENTO = "planejamento", "Rascunho de planejamento de aula"
    ATIVIDADE = "atividade", "Sugestão de atividades"
    AVALIACAO = "avaliacao", "Apoio à elaboração de avaliação"
    RESUMO_INDICADORES = "resumo_indicadores", "Resumo dos indicadores da escola"


class Estado(models.TextChoices):
    PROCESSANDO = "processando", "Processando"
    PENDENTE = "pendente", "Aguardando revisão"
    ACEITA = "aceita", "Aceita"
    EDITADA = "editada", "Aceita com edição"
    REJEITADA = "rejeitada", "Rejeitada"
    FALHOU = "falhou", "Falhou"


class Sugestao(models.Model):
    """Resultado da IA: sempre um rascunho que uma pessoa revisa; nunca altera dados escolares.

    Não guarda o pedido (só impressão digital e tamanho), apenas o texto gerado.
    """

    escola = models.ForeignKey(
        "instituicoes.Escola", on_delete=models.PROTECT, related_name="sugestoes_ia"
    )
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="sugestoes_ia"
    )
    tipo = models.CharField(max_length=20, choices=Tipo.choices)
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.PROCESSANDO)
    provedor = models.CharField(max_length=30)
    pedido_hash = models.CharField(max_length=64)
    pedido_tamanho = models.PositiveIntegerField(default=0)
    texto = models.TextField(blank=True, default="")
    texto_final = models.TextField(blank=True, default="")
    tokens_entrada = models.PositiveIntegerField(null=True, blank=True)
    tokens_saida = models.PositiveIntegerField(null=True, blank=True)
    revisado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    revisado_em = models.DateTimeField(null=True, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("-criado_em", "-pk")
        indexes = [models.Index(fields=["usuario", "criado_em"], name="ia_sugestao_usuario_dia")]

    def __str__(self):
        return f"Sugestão {self.pk} ({self.tipo})"
