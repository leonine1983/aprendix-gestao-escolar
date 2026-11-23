from django.contrib.auth.views import LoginView, LogoutView

from apps.auditoria.services import registrar

from . import tentativas


class EntrarView(LoginView):
    template_name = "identidade/entrar.html"
    redirect_authenticated_user = True

    def post(self, request, *args, **kwargs):
        email = request.POST.get("username", "")
        if tentativas.bloqueado(email, tentativas.ip_da_requisicao(request)):
            # Não verifica a senha e não registra nova tentativa: o volume de registros
            # de um atacante fica limitado pelo próprio bloqueio.
            contexto = self.get_context_data(form=self.get_form(), bloqueado=True)
            return self.render_to_response(contexto, status=429)
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        usuario = form.get_user()
        tentativas.registrar_tentativa(
            usuario.email, tentativas.ip_da_requisicao(self.request), sucesso=True
        )
        resposta = super().form_valid(form)
        registrar("login.sucesso", "Usuario", usuario.pk, usuario=usuario, request=self.request)
        return resposta

    def form_invalid(self, form):
        email = self.request.POST.get("username", "")
        tentativas.registrar_tentativa(
            email, tentativas.ip_da_requisicao(self.request), sucesso=False
        )
        # Só o e-mail digitado (truncado), nunca a senha.
        registrar(
            "login.falhou",
            "Usuario",
            "",
            contexto={"email_informado": tentativas.normalizar_email(email)},
            request=self.request,
        )
        return super().form_invalid(form)


class SairView(LogoutView):
    """Só POST (o Django já recusa GET): evita logout forçado por link ou imagem."""
