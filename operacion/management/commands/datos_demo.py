"""Datos inventados para la demostración. Se niega a correr si ya hay solicitudes."""
import os
import random
from datetime import timedelta

from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from operacion import mapa
from operacion.models import Solicitud
from operacion.permisos import GESTION, TERRENO

CUENTAS = (("gestion", "Ana", "Gestión", GESTION), ("terreno1", "Javier", "Terreno", TERRENO),
           ("terreno2", "Rosa", "Terreno", TERRENO))
URBANOS = ("Maipú Centro", "Pajaritos Sur", "Los Héroes", "Templo Votivo", "Hospital-Campos de Batalla",
           "Clotario Blest", "Sol Poniente", "Riesco-Central")


class Command(BaseCommand):
    help = __doc__

    def handle(self, *args, **opciones):
        clave = os.environ.get("DEMO_CLAVE")
        if not clave:
            raise CommandError("Define DEMO_CLAVE.")
        if Solicitud.objects.exists():
            self.stdout.write("Ya hay solicitudes: no se cambia nada.")
            return
        for usuario, nombre, apellido, grupo in CUENTAS:
            cuenta, _ = User.objects.get_or_create(username=usuario, defaults={"first_name": nombre,
                                                                              "last_name": apellido})
            cuenta.set_password(clave)
            cuenta.save()
            cuenta.groups.add(Group.objects.get_or_create(name=grupo)[0])
        azar = random.Random(7)  # noqa: S311 — datos de ejemplo reproducibles
        for n in range(14):
            barrio = URBANOS[n % len(URBANOS)]
            latitud, longitud = mapa.centro_de(barrio)
            Solicitud.objects.create(
                creada=timezone.now() - timedelta(hours=azar.choice((1, 3, 6, 9, 14, 26, 30, 40, 52))),
                nombre=f"Persona de ejemplo {n + 1}", telefono=f"+569000000{n:02d}",
                direccion=f"Calle Ejemplo {100 + 37 * n}", barrio=barrio,
                latitud=latitud + azar.uniform(-0.004, 0.004), longitud=longitud + azar.uniform(-0.004, 0.004),
                agua_dentro=n % 5 == 0, aguas_servidas=n == 10, electrodependiente=n % 6 == 1,
                movilidad_reducida=n % 4 == 2)
        # Una repetida, para mostrar la sugerencia: la misma casa, escrita de otra forma y con otro teléfono
        primera = Solicitud.objects.get(nombre="Persona de ejemplo 3")
        Solicitud.objects.create(
            creada=timezone.now(), nombre="Persona de ejemplo 15", telefono="+56900000099",
            direccion=primera.direccion.upper(), barrio=primera.barrio, latitud=primera.latitud,
            longitud=primera.longitud, electrodependiente=True)
        self.stdout.write("Listo: 15 solicitudes y 3 cuentas (gestion, terreno1, terreno2).")
