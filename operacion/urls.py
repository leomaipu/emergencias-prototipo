from django.urls import path

from operacion import pwa, views

urlpatterns = [
    path("", views.inicio, name="inicio"),
    path("pedir/", views.pedir, name="pedir"),
    path("pedir/recibido/", views.pedido_recibido, name="pedido_recibido"),
    path("bandeja/", views.bandeja, name="bandeja"),
    path("planificar/", views.planificar, name="planificar"),
    path("rutas/", views.rutas, name="rutas"),
    path("rutas/<int:ruta_id>/aprobar/", views.aprobar, name="aprobar"),
    path("rutas/<int:ruta_id>/descartar/", views.descartar, name="descartar"),
    path("ordenes/", views.ordenes, name="ordenes"),
    path("ordenes/<int:ruta_id>/", views.orden, name="orden"),
    path("ordenes/<int:ruta_id>/cuadrilla/", views.cambiar_cuadrilla, name="cambiar_cuadrilla"),
    path("ordenes/<int:ruta_id>/cancelar/", views.cancelar, name="cancelar"),
    path("solicitudes/<uuid:solicitud_id>/", views.solicitud, name="solicitud"),
    path("solicitudes/<uuid:solicitud_id>/repetida/", views.decidir_repetida, name="decidir_repetida"),
    path("importar/", views.importar, name="importar"),
    path("mis-rutas/", views.mis_rutas, name="mis_rutas"),
    path("mis-rutas/<int:ruta_id>/", views.terreno, name="terreno"),
    path("mis-rutas/<int:ruta_id>/iniciar/", views.iniciar, name="iniciar"),
    path("paradas/<int:parada_id>/registrar/", views.registrar, name="registrar"),
    path("paradas/<int:parada_id>/sincronizar/", views.sincronizar, name="sincronizar"),
    path("paradas/<int:parada_id>/foto/", views.foto, name="foto"),
    path("sw.js", pwa.trabajador, name="trabajador"),
    path("manifest.webmanifest", pwa.manifiesto, name="manifiesto"),
    path("sin-conexion/", pwa.sin_conexion, name="sin_conexion"),
    path("salud/", views.salud, name="salud"),
]
