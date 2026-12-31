"""Entrada con tope de intentos fallidos. Se cuenta por usuario e IP: nadie puede bloquear la cuenta de otra persona."""
import unicodedata
from hashlib import sha256

from django.conf import settings
from django.contrib.auth.views import LoginView
from ingreso_directorio.django.axes import usuario_para_axes

from operacion import limites

VENTANA = 15 * 60
FALLOS_POR_CUENTA = 5
FALLOS_POR_IP = 50


class Entrar(LoginView):
    template_name = "operacion/entrar.html"
    redirect_authenticated_user = True
    extra_context = {"cuenta_de_red": settings.INGRESO_DIRECTORIO["HABILITADO"]}

    def _claves(self) -> dict[str, int]:
        ip = limites.ip_de(self.request)
        # «ana», «ANA» y «MAIPU\\ana» son la misma persona y comparten el cupo.
        escrito = unicodedata.normalize("NFKC", self.request.POST.get("username", ""))
        usuario = sha256(usuario_para_axes(self.request, {"username": escrito}).encode()).hexdigest()
        return {f"entrar:{ip}:{usuario}": FALLOS_POR_CUENTA, f"entrar:{ip}": FALLOS_POR_IP}

    def post(self, request, *args, **kwargs):
        if any(limites.cuenta(clave) >= tope for clave, tope in self._claves().items()):
            return self.render_to_response(self.get_context_data(form=self.get_form_class()(), bloqueado=True),
                                           status=429)
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        for clave in self._claves():
            limites.suma(clave, VENTANA)
        return super().form_invalid(form)
