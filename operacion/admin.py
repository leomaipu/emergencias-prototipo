"""Consulta desde el admin. Los cambios de estado pasan solo por `servicios`, que valida y deja auditoría."""
from django.contrib import admin

from operacion.models import Evento, Importacion, Ruta, Solicitud, Vehiculo


class SoloLectura(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Solicitud)
class SolicitudAdmin(SoloLectura):
    list_display = ("direccion", "barrio", "estado", "creada")
    list_filter = ("estado", "barrio")
    search_fields = ("direccion",)


@admin.register(Ruta)
class RutaAdmin(SoloLectura):
    list_display = ("codigo", "sector", "estado", "responsable")
    list_filter = ("estado",)


@admin.register(Evento)
class EventoAdmin(SoloLectura):
    list_display = ("momento", "actor", "accion", "ruta")


@admin.register(Importacion)
class ImportacionAdmin(SoloLectura):
    list_display = ("iniciada", "terminada", "estado", "actor")


@admin.register(Vehiculo)
class VehiculoAdmin(admin.ModelAdmin):
    """Se desactivan, no se borran: las órdenes antiguas los mencionan."""

    list_display = ("nombre", "patente", "activo")
    list_editable = ("activo",)

    def has_delete_permission(self, request, obj=None):
        return False
