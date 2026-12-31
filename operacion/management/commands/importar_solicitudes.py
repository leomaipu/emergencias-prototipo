"""Importa desde las fuentes externas. Pensado para una tarea programada: termina con error si algo falló."""
from django.core.management.base import BaseCommand, CommandError

from nucleo.dominio import ErrorDeNegocio
from operacion.importacion import importar
from operacion.models import Importacion


class Command(BaseCommand):
    help = __doc__

    def handle(self, *args, **opciones):
        try:
            importacion = importar()
        except ErrorDeNegocio as error:
            raise CommandError(str(error)) from None
        for resultado in importacion.resultado:
            self.stdout.write(" · ".join(f"{k}: {v}" for k, v in resultado.items()))
        if importacion.estado != Importacion.Estado.COMPLETA:
            raise CommandError(f"Importación {importacion.get_estado_display().lower()}.")
