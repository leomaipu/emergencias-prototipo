"""Importa desde las fuentes externas. Termina con error si algo falló o hay registros por revisar."""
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
        if any(r["dudosas"] or (r["otras"] and not r["nuevas"] + r["actualizadas"] + r["sin_cambios"] + r["anteriores"])
               for r in importacion.resultado):
            raise CommandError("Se guardó lo legible, pero hay registros por revisar en el origen.")
