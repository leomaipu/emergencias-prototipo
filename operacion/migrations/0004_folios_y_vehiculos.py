"""Las rutas ya aprobadas pasan a ser órdenes con folio, y se crean los dos vehículos con que se operaba."""
from django.db import migrations


def completar(apps, _esquema):
    ruta, vehiculo = apps.get_model("operacion", "Ruta"), apps.get_model("operacion", "Vehiculo")
    for folio, fila in enumerate(ruta.objects.exclude(estado="sugerida").order_by("pk"), 1):
        ruta.objects.filter(pk=fila.pk).update(folio=folio, aprobada=fila.creada)
    for n in (1, 2):
        vehiculo.objects.get_or_create(nombre=f"Vehículo {n}")


class Migration(migrations.Migration):
    dependencies = [("operacion", "0003_repetidas_ordenes_importacion")]
    operations = [migrations.RunPython(completar, migrations.RunPython.noop)]
