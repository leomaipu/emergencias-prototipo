import re

from django import forms
from django.contrib.auth.models import User
from django.utils.dateparse import parse_datetime

from nucleo.textos import telefono_chileno
from operacion import mapa
from operacion.models import Solicitud, Vehiculo
from operacion.permisos import TERRENO
from operacion.servicios import MOTIVOS


class SolicitudForm(forms.ModelForm):
    """Pide solo lo necesario para llegar con sacos. No pide RUT (minimización de datos, Ley 21.719)."""

    barrio = forms.ChoiceField(label="Barrio")
    sitio = forms.CharField(required=False, widget=forms.TextInput(attrs={"tabindex": "-1", "autocomplete": "off"}))

    class Meta:
        model = Solicitud
        fields = ["direccion", "barrio", "agua_dentro", "aguas_servidas", "electrodependiente", "movilidad_reducida",
                  "nombre", "telefono"]
        labels = {"direccion": "Calle y número", "nombre": "Tu nombre", "telefono": "Teléfono"}
        widgets = {
            "direccion": forms.TextInput(attrs={"autocomplete": "street-address"}),
            "nombre": forms.TextInput(attrs={"autocomplete": "name"}),
            "telefono": forms.TextInput(attrs={"type": "tel", "autocomplete": "tel", "inputmode": "tel"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["barrio"].choices = [("", "Elige tu barrio")] + [(b, b) for b in mapa.barrios()]
        for nombre, campo in self.fields.items():
            if self.is_bound and nombre in self.errors:
                campo.widget.attrs |= {"aria-invalid": "true", "aria-describedby": f"error-{nombre}"}

    def clean_direccion(self):
        direccion = " ".join(self.cleaned_data["direccion"].split())
        if not re.search(r"\d", direccion):
            raise forms.ValidationError("Falta el número de la casa o departamento.")
        return direccion

    def clean_telefono(self):
        if telefono := telefono_chileno(self.cleaned_data["telefono"]):
            return telefono
        raise forms.ValidationError("Escribe los 9 dígitos, por ejemplo 9 1234 5678.")

    @property
    def es_robot(self) -> bool:
        return bool(self.data.get("sitio"))


class CuadrillaForm(forms.Form):
    responsable = forms.ModelChoiceField(
        User.objects.none(), error_messages={"required": "Elige a la persona responsable."})
    vehiculo = forms.ModelChoiceField(
        Vehiculo.objects.none(), error_messages={"required": "Elige el vehículo."})

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["responsable"].queryset = equipo_de_terreno()
        self.fields["vehiculo"].queryset = Vehiculo.objects.filter(activo=True)


class ParadaForm(forms.Form):
    resultado = forms.ChoiceField(choices=[("entregada", "Entregué los sacos"), ("no_entregada", "No pude entregar")],
                                  error_messages={"required": "Indica si entregaste o no."})
    sacos = forms.IntegerField(required=False, min_value=1)
    foto = forms.FileField(required=False)
    envio = forms.UUIDField(required=False)
    usuario = forms.IntegerField(required=False)
    ocurrida = forms.CharField(required=False)
    motivo = forms.ChoiceField(required=False, choices=[("", "")] + [(m, m) for m in MOTIVOS])

    def clean_ocurrida(self):
        """Una hora ilegible no invalida la entrega: se usará la del servidor."""
        try:
            hora = parse_datetime(self.cleaned_data["ocurrida"])
        except ValueError:
            return None
        return hora if hora and hora.tzinfo else None


def equipo_de_terreno():
    return User.objects.filter(is_active=True, groups__name=TERRENO).order_by("first_name")


class CancelarForm(forms.Form):
    motivo = forms.CharField(max_length=200)
