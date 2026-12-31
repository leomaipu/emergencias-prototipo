from django.contrib import admin
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LogoutView
from django.urls import include, path

from operacion.acceso import Entrar

admin.site.login = login_required(admin.site.login)  # una sola puerta de entrada, con tope de intentos

urlpatterns = [
    path("entrar/", Entrar.as_view(), name="entrar"),
    path("salir/", LogoutView.as_view(), name="salir"),
    path("admin/", admin.site.urls),
    path("", include("operacion.urls")),
]
