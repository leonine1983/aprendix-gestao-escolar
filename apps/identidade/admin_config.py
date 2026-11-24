from django.contrib.admin.apps import AdminConfig


class AdminComMfaConfig(AdminConfig):
    """Substitui `django.contrib.admin` por um site que exige MFA verificado."""

    default_site = "apps.identidade.admin_site.AdminSiteMfa"
