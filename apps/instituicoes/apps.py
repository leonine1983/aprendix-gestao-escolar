from django.apps import AppConfig


class InstituicoesConfig(AppConfig):
    name = "apps.instituicoes"
    label = "instituicoes"
    verbose_name = "Instituições"

    def ready(self):
        from apps.identidade import mfa

        from .models import Papel, Vinculo

        administrativos = (Papel.ADMIN_REDE, Papel.GESTOR, Papel.SECRETARIA, Papel.COORDENADOR)

        def papel_administrativo(usuario):
            # Consulta direta (sem policies, que depende do MFA) para evitar recursão.
            vinculos = Vinculo.objects.vigentes().filter(usuario=usuario)
            return vinculos.filter(papel__in=administrativos).exists()

        mfa.registrar_regra(papel_administrativo)

        def administrador_da_rede(usuario):
            vinculos = Vinculo.objects.vigentes().filter(usuario=usuario)
            return vinculos.filter(papel=Papel.ADMIN_REDE).exists()

        mfa.registrar_regra_sem_email(administrador_da_rede)
