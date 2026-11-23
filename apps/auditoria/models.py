from django.db import models


class RegistroImutavelError(Exception):
    """Tentativa de alterar ou apagar um registro de auditoria."""


class RegistroQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise RegistroImutavelError("Registros de auditoria não podem ser alterados.")

    def delete(self):
        raise RegistroImutavelError("Registros de auditoria não podem ser apagados.")


class RegistroAuditoria(models.Model):
    """Trilha append-only de ações relevantes.

    Sem ForeignKey para usuário: o registro precisa sobreviver a qualquer mudança
    ou remoção da conta, então guarda o id e um instantâneo do e-mail.
    Proteção em três camadas: ORM (save/delete/update), gatilho no PostgreSQL
    (migration 0002) e, em produção, papel de banco sem UPDATE/DELETE (Fase 10).
    """

    usuario_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    usuario_email = models.CharField(max_length=254, blank=True)
    acao = models.CharField(max_length=60, db_index=True)
    entidade = models.CharField(max_length=80)
    entidade_id = models.CharField(max_length=64, blank=True)
    escola_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    antes = models.JSONField(null=True, blank=True)
    depois = models.JSONField(null=True, blank=True)
    contexto = models.JSONField(default=dict, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    id_requisicao = models.CharField(max_length=64, blank=True)
    criado_em = models.DateTimeField(auto_now_add=True, db_index=True)

    objects = RegistroQuerySet.as_manager()

    class Meta:
        verbose_name = "registro de auditoria"
        verbose_name_plural = "registros de auditoria"
        ordering = ("-criado_em", "-id")
        indexes = [models.Index(fields=["entidade", "entidade_id"])]

    def __str__(self):
        return f"{self.criado_em:%Y-%m-%d %H:%M:%S} {self.acao} {self.entidade}#{self.entidade_id}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise RegistroImutavelError("Registros de auditoria não podem ser alterados.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RegistroImutavelError("Registros de auditoria não podem ser apagados.")
