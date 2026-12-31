"""Entrada con tope de intentos fallidos. Se cuenta por usuario e IP: nadie puede bloquear la cuenta de otra persona."""
import unicodedata
from hashlib import sha256

from django.contrib.auth.views import LoginView

from operacion import limites

VENTANA = 15 * 60
FALLOS_POR_CUENTA = 5
FALLOS_POR_IP = 50


class Entrar(LoginView):
    template_name = "operacion/entrar.html"
    redirect_authenticated_user = True

    def _claves(self) -> dict[str, int]:
        ip = limites.ip_de(self.request)
        escrito = unicodedata.normalize("NFKC", self.request.POST.get("username", "")).strip().lower()  # como Django
        usuario = sha256(escrito.encode()).hexdigest()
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
