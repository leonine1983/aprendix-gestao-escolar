from django.contrib.auth.forms import SetPasswordForm
from django.contrib.auth.views import LoginView, LogoutView
from django.shortcuts import redirect, render
from django.views import View

from apps.auditoria.services import registrar

from . import ativacao, mfa, tentativas
from .views_mfa import _com_next


class EntrarView(LoginView):
    template_name = "identidade/entrar.html"
    redirect_authenticated_user = True

    def get_success_url(self):
        destino = super().get_success_url()
        usuario = self.request.user
        if not mfa.verificado(usuario) and (mfa.exige_mfa(usuario) or mfa.tem_dispositivo(usuario)):
            return _com_next("identidade:mfa", destino)
        return destino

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


class AtivarView(View):
    """Define a senha da conta por link de uso único. Link inválido, vencido ou já usado: a
    mesma resposta, sem dizer qual (e sem confirmar se a conta existe)."""

    def _usuario(self, uidb64, token):
        return ativacao.usuario_do_link(uidb64, token)

    def get(self, request, uidb64, token):
        usuario = self._usuario(uidb64, token)
        if usuario is None:
            return render(request, "identidade/ativar_invalido.html", status=400)
        return render(request, "identidade/ativar.html", {"form": SetPasswordForm(usuario)})

    def post(self, request, uidb64, token):
        usuario = self._usuario(uidb64, token)
        if usuario is None:
            return render(request, "identidade/ativar_invalido.html", status=400)
        form = SetPasswordForm(usuario, request.POST)
        if not form.is_valid():
            return render(request, "identidade/ativar.html", {"form": form}, status=400)
        form.save()
        registrar("conta.senha_definida", "Usuario", usuario.pk, usuario=usuario, request=request)
        return redirect("identidade:entrar")
