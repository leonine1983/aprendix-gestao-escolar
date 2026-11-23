from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone


class UsuarioManager(BaseUserManager):
    use_in_migrations = True

    def get_by_natural_key(self, username):
        # Login sem diferenciar maiúsculas (ModelBackend usa este método).
        return self.get(email__iexact=(username or "").strip())

    def _criar(self, email, password, **extra):
        if not email:
            raise ValueError("O e-mail é obrigatório.")
        usuario = self.model(email=email, **extra)
        # Sem senha utilizável por padrão: nunca existe senha em texto puro nem padrão.
        usuario.set_password(password)
        usuario.save(using=self._db)
        return usuario

    def create_user(self, email, password=None, **extra):
        extra.setdefault("is_staff", False)
        extra.setdefault("is_superuser", False)
        return self._criar(email, password, **extra)

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        if not password:
            raise ValueError("Superusuário exige senha.")
        return self._criar(email, password, **extra)


class Usuario(AbstractBaseUser, PermissionsMixin):
    """Conta de acesso. Login por e-mail; dados pessoais ficam fora desta tabela.

    Permissões sobre dados escolares NÃO vêm daqui: vêm dos vínculos
    (apps.instituicoes.Vinculo). `is_superuser` serve apenas ao admin do Django.
    """

    # Sempre gravado em minúsculas (ver save). A parte local de um e-mail pode, em tese,
    # diferenciar maiúsculas; na prática nenhum provedor relevante o faz.
    email = models.EmailField("e-mail", max_length=254, unique=True)
    nome = models.CharField("nome", max_length=150, blank=True)
    is_active = models.BooleanField("ativo", default=True)
    is_staff = models.BooleanField("acesso ao admin", default=False)
    date_joined = models.DateTimeField("criado em", default=timezone.now)

    objects = UsuarioManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    class Meta:
        verbose_name = "usuário"
        verbose_name_plural = "usuários"
        constraints = [
            # E-mail único sem diferenciar maiúsculas: evita contas duplicadas por caixa.
            models.UniqueConstraint(Lower("email"), name="usuario_email_unico_ci"),
        ]

    def clean(self):
        super().clean()
        self.email = self.email.strip().lower()

    def save(self, *args, **kwargs):
        self.email = (self.email or "").strip().lower()
        super().save(*args, **kwargs)

    def get_short_name(self):
        return self.nome or self.email

    def __str__(self):
        return self.email


class TentativaLogin(models.Model):
    """Tentativa de login, para limitar força bruta.

    Guarda o e-mail digitado (existente ou não) e o IP de REMOTE_ADDR. Nunca guarda
    senha. É dado operacional descartável: `limpar_tentativas_login` apaga as antigas.
    """

    email = models.CharField(max_length=254)
    ip = models.GenericIPAddressField(null=True, blank=True)
    sucesso = models.BooleanField()
    criado_em = models.DateTimeField(default=timezone.now)

    class Meta:
        verbose_name = "tentativa de login"
        verbose_name_plural = "tentativas de login"
        indexes = [
            models.Index(fields=["email", "criado_em"]),
            models.Index(fields=["ip", "criado_em"]),
        ]

    def __str__(self):
        return (
            f"{self.criado_em:%Y-%m-%d %H:%M:%S} {self.email} {'ok' if self.sucesso else 'falha'}"
        )
