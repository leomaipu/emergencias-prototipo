from uuid import UUID

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count, Sum
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from nucleo.dominio import Conflicto, ErrorDeNegocio, PlanificadorNoDisponible
from operacion import importacion, limites, mapa, pwa, repetidas, servicios
from operacion.forms import CancelarForm, CuadrillaForm, ParadaForm, SolicitudForm, equipo_de_terreno
from operacion.models import Evento, Importacion, Parada, Ruta, Solicitud, Vehiculo
from operacion.permisos import GESTION, TERRENO, exige, tiene


@login_required
@require_GET
def inicio(peticion):
    if tiene(peticion.user, GESTION):
        return redirect("bandeja")
    if tiene(peticion.user, TERRENO):
        return redirect("mis_rutas")
    return render(peticion, "operacion/sin_perfil.html", status=403)


def _es_parcial(peticion) -> bool:
    return peticion.headers.get("HX-Request") == "true" and "HX-History-Restore-Request" not in peticion.headers


# --- Vecinos -----------------------------------------------------------------------------------------

def _supera_el_tope(peticion) -> bool:
    return limites.suma(f"pedir:{limites.ip_de(peticion)}", 3600) > settings.OPERACION["SOLICITUDES_POR_HORA"]


@require_http_methods(["GET", "POST"])
def pedir(peticion):
    formulario = SolicitudForm(peticion.POST or None)
    if peticion.method == "POST" and formulario.is_valid():
        if formulario.es_robot:
            return redirect("pedido_recibido")
        if _supera_el_tope(peticion):
            formulario.add_error(None, "Recibimos muchas solicitudes desde esta conexión. Llama al 1418.")
            return render(peticion, "operacion/pedir.html", {"formulario": formulario}, status=429)
        solicitud = formulario.save(commit=False)
        solicitud.creada = timezone.now()
        punto = mapa.centro_de(solicitud.barrio)
        if punto:
            solicitud.latitud, solicitud.longitud = punto
            solicitud.ubicacion_aproximada = True
        solicitud.save()
        return redirect("pedido_recibido")
    return render(peticion, "operacion/pedir.html", {"formulario": formulario},
                  status=422 if formulario.is_bound else 200)


@require_GET
def pedido_recibido(peticion):
    return render(peticion, "operacion/pedido_recibido.html")


# --- Oficina -----------------------------------------------------------------------------------------

def _marcadores(solicitudes) -> list[dict]:
    puntos = []
    for s in solicitudes:
        if s.punto:
            x, y = mapa.proyectar(s.latitud, s.longitud)
            puntos.append({"x": x, "y": y, "nivel": s.prioridad.nivel.value.lower()})
    return puntos


@exige(GESTION)
@require_GET
def bandeja(peticion):
    barrio = peticion.GET.get("barrio", "")
    solicitudes = servicios.bandeja(barrio)
    parecidas = repetidas.sugeridas()
    for s in solicitudes:
        s.parecidas = len(parecidas.get(s.pk, []))
    contexto = {
        "solicitudes": solicitudes, "importa": importacion.configurada(), "ultima": Importacion.objects.first(),
        "barrio": barrio, "marcadores": _marcadores(solicitudes), "capas": mapa.capas(),
        "encuadre": mapa.encuadre([(s.latitud, s.longitud) for s in solicitudes if s.punto]),
        "barrios": sorted(set(Solicitud.objects.filter(estado=Solicitud.Estado.PENDIENTE)
                              .values_list("barrio", flat=True))),
        "vehiculos": Vehiculo.objects.filter(activo=True).count(),
    }
    plantilla = "operacion/parciales/lista.html" if _es_parcial(peticion) else "operacion/bandeja.html"
    return render(peticion, plantilla, contexto)


def _identificadores(peticion) -> set[str]:
    try:
        return {str(UUID(valor)) for valor in peticion.POST.getlist("solicitud")}
    except ValueError as error:
        raise ErrorDeNegocio("La selección no es válida. Actualiza la bandeja.") from error


def _exigir_sin_repetidas(ids: set[str]) -> None:
    """Dos solicitudes de la misma casa en una selección serían dos entregas: alguien debe decidir primero."""
    for una, sugerencias in repetidas.sugeridas().items():
        for s in sugerencias:
            if {str(una), str(s.otra.pk)} <= ids:
                raise ErrorDeNegocio(f"Elegiste dos solicitudes que parecen la misma ({s.otra.direccion}). "
                                     "Revisa «Posible repetida» antes de proponer rutas.")


@exige(GESTION)
@require_POST
def planificar(peticion):
    try:
        ids = _identificadores(peticion)
        _exigir_sin_repetidas(ids)
        _, sin_asignar = servicios.proponer_rutas(ids, peticion.user)
    except ErrorDeNegocio as error:
        messages.error(peticion, str(error))
        return redirect("bandeja")
    except PlanificadorNoDisponible:
        messages.error(peticion, "El motor de rutas no responde. Las solicitudes siguen en la bandeja.")
        return redirect("bandeja")
    if sin_asignar:
        messages.warning(peticion, f"{len(sin_asignar)} no entraron en una ruta y siguen en la bandeja.")
    return redirect("rutas")


def _con_dibujo(rutas) -> tuple[list[Ruta], str]:
    puntos = [settings.OPERACION["ORIGEN"]]
    for n, ruta in enumerate(rutas):
        ruta.color = n % 4 + 1
        ruta.lista = list(ruta.paradas.all())
        ruta.sacos = sum(p.sacos_planificados for p in ruta.lista)
        ruta.camino = mapa.trazo(ruta.trazado)
        puntos += ruta.trazado
        for p in ruta.lista:
            if p.solicitud.punto:
                p.x, p.y = mapa.proyectar(p.solicitud.latitud, p.solicitud.longitud)
                puntos.append((p.solicitud.latitud, p.solicitud.longitud))
    return rutas, mapa.encuadre(puntos)


@exige(GESTION)
@require_GET
def rutas(peticion):
    lista, encuadre = _con_dibujo(list(
        Ruta.objects.exclude(estado__in=Ruta.CERRADAS).select_related("responsable", "vehiculo")
        .prefetch_related("paradas__solicitud")))
    ox, oy = mapa.proyectar(*settings.OPERACION["ORIGEN"])
    return render(peticion, "operacion/rutas.html", {
        "rutas": lista, "capas": mapa.capas(), "encuadre": encuadre, "origen": {"x": ox, "y": oy},
        "origen_nombre": settings.OPERACION["ORIGEN_NOMBRE"], "equipo": equipo_de_terreno(),
        "vehiculos": Vehiculo.objects.filter(activo=True),
        "capacidad": settings.OPERACION["CAPACIDAD_SACOS"],
        "terminadas": Ruta.objects.filter(estado=Ruta.Estado.TERMINADA).count(),
        "entregados": Parada.objects.aggregate(t=Sum("sacos_entregados"))["t"] or 0,
    })


def _cuadrilla(peticion) -> tuple:
    formulario = CuadrillaForm(peticion.POST)
    if not formulario.is_valid():
        raise ErrorDeNegocio(next(iter(formulario.errors.values()))[0])
    return formulario.cleaned_data["responsable"], formulario.cleaned_data["vehiculo"]


@exige(GESTION)
@require_POST
def aprobar(peticion, ruta_id: int):
    try:
        ruta = servicios.aprobar(ruta_id, *_cuadrilla(peticion), peticion.user)
        messages.success(peticion, f"Orden {ruta.codigo} asignada a {ruta.responsable.get_full_name()}.")
    except Ruta.DoesNotExist as error:
        raise Http404 from error
    except ErrorDeNegocio as error:
        messages.error(peticion, str(error))
    return redirect("rutas")


@exige(GESTION)
@require_POST
def descartar(peticion, ruta_id: int):
    try:
        servicios.descartar(ruta_id, peticion.user)
        messages.success(peticion, "Ruta descartada. Sus solicitudes volvieron a la bandeja.")
    except Ruta.DoesNotExist as error:
        raise Http404 from error
    except ErrorDeNegocio as error:
        messages.error(peticion, str(error))
    return redirect("rutas")


@exige(GESTION)
@require_GET
def ordenes(peticion):
    """Historial: toda orden aprobada, también las terminadas y canceladas."""
    lista = Ruta.objects.filter(folio__isnull=False).select_related("responsable", "vehiculo").annotate(
        sacos=Sum("paradas__sacos_entregados"), total=Count("paradas")).order_by("-folio")
    pagina = Paginator(lista, 25).get_page(peticion.GET.get("pagina"))
    return render(peticion, "operacion/ordenes.html", {"pagina": pagina})


@exige(GESTION)
@require_GET
def orden(peticion, ruta_id: int):
    ruta = get_object_or_404(Ruta.objects.select_related("responsable", "vehiculo"), pk=ruta_id, folio__isnull=False)
    paradas = list(ruta.paradas.select_related("solicitud").prefetch_related("solicitud__repetidas"))
    return render(peticion, "operacion/orden.html", {
        "ruta": ruta, "paradas": paradas, "sacos": sum(p.sacos_planificados for p in paradas),
        "entregados": sum(p.sacos_entregados or 0 for p in paradas),
        "origen_nombre": settings.OPERACION["ORIGEN_NOMBRE"],
        "eventos": Evento.objects.filter(ruta=ruta).select_related("actor", "solicitud"),
        "equipo": equipo_de_terreno(), "vehiculos": Vehiculo.objects.filter(activo=True)})


def _cambiar_orden(peticion, ruta_id: int, cambio, exito: str):
    try:
        cambio()
        messages.success(peticion, exito)
    except Ruta.DoesNotExist as error:
        raise Http404 from error
    except ErrorDeNegocio as error:
        messages.error(peticion, str(error))
    return redirect("orden", ruta_id=ruta_id)


@exige(GESTION)
@require_POST
def cambiar_cuadrilla(peticion, ruta_id: int):
    return _cambiar_orden(peticion, ruta_id, lambda: servicios.cambiar_cuadrilla(
        ruta_id, *_cuadrilla(peticion), peticion.user), "Cuadrilla actualizada.")


@exige(GESTION)
@require_POST
def cancelar(peticion, ruta_id: int):
    formulario = CancelarForm(peticion.POST)
    if formulario.has_error("motivo", "max_length"):
        messages.error(peticion, "El motivo es muy largo: usa hasta 200 caracteres.")
        return redirect("orden", ruta_id=ruta_id)
    motivo = formulario.cleaned_data["motivo"] if formulario.is_valid() else ""
    return _cambiar_orden(peticion, ruta_id, lambda: servicios.cancelar(ruta_id, motivo, peticion.user),
        "Orden cancelada. Sus solicitudes volvieron a la bandeja.")


@exige(GESTION)
@require_GET
def solicitud(peticion, solicitud_id: UUID):
    ficha = get_object_or_404(
        Solicitud.objects.select_related("principal").prefetch_related("repetidas"), pk=solicitud_id)
    return render(peticion, "operacion/solicitud.html", {
        "s": ficha, "sugerencias": repetidas.sugeridas().get(ficha.pk, []),
        "paradas": ficha.paradas.select_related("ruta"),
        "eventos": Evento.objects.filter(solicitud=ficha).select_related("actor", "ruta")})


@exige(GESTION)
@require_POST
def decidir_repetida(peticion, solicitud_id: UUID):
    decision = peticion.POST.get("decision")
    try:
        otra = UUID(peticion.POST.get("otra", ""))
        if decision == "unir":
            repetidas.unir(solicitud_id, otra, peticion.user)
            messages.success(peticion, "Quedaron unidas: se hará una sola entrega.")
            return redirect("solicitud", solicitud_id=otra)
        elif decision == "distintas":
            repetidas.marcar_distintas(solicitud_id, otra, peticion.user)
            messages.success(peticion, "Seguirán por separado.")
        elif decision == "separar":
            repetidas.separar(otra, peticion.user)
            messages.success(peticion, "Separadas. La solicitud volvió a la bandeja.")
        else:
            raise ValueError
    except ValueError:
        messages.error(peticion, "No entendimos la decisión. Vuelve a intentarlo.")
    except ErrorDeNegocio as error:
        messages.error(peticion, str(error))
    return redirect("solicitud", solicitud_id=solicitud_id)


@exige(GESTION)
@require_POST
def importar(peticion):
    try:
        hecha = importacion.importar(peticion.user)
    except ErrorDeNegocio as error:
        messages.error(peticion, str(error))
        return redirect("bandeja")
    nuevas = sum(r.get("nuevas", 0) for r in hecha.resultado)
    messages.success(peticion, f"Importación terminada. Solicitudes nuevas: {nuevas}.")
    for r in hecha.resultado:
        if "falla" in r:
            messages.error(peticion, f"{r['fuente']}: {r['falla']}")
            continue
        if r["dudosas"]:
            messages.warning(peticion, f"{r['fuente']}: registros que no se pudieron leer: {r['dudosas']}. "
                                       "Revísalos en el sistema de origen.")
        if r["anteriores"] or r["otras"]:
            messages.info(peticion, f"{r['fuente']}: no se trajeron {r['anteriores']} anteriores a la fecha elegida "
                                    f"ni {r['otras']} que piden otra cosa.")
        if r["otras"] and not r["nuevas"] + r["actualizadas"] + r["sin_cambios"] + r["anteriores"]:
            messages.warning(peticion, f"{r['fuente']}: ningún registro pide sacos. Si no es lo esperado, revisa la "
                                       "configuración de la fuente.")
    return redirect("bandeja")


# --- Terreno -----------------------------------------------------------------------------------------

@exige(TERRENO)
@require_GET
def mis_rutas(peticion):
    propias = Ruta.objects.filter(responsable=peticion.user).exclude(
        estado__in=[Ruta.Estado.SUGERIDA, Ruta.Estado.CANCELADA])
    respuesta = render(peticion, "operacion/mis_rutas.html", {
        "activas": propias.exclude(estado=Ruta.Estado.TERMINADA).prefetch_related("paradas"),
        "terminadas": propias.filter(estado=Ruta.Estado.TERMINADA)[:10]})
    respuesta[pwa.SIN_CONEXION] = "si"
    return respuesta


def _contexto_terreno(ruta: Ruta, **extra) -> dict:
    paradas = list(ruta.paradas.select_related("solicitud").prefetch_related("solicitud__repetidas"))
    pendientes = [p for p in paradas if p.resultado == Parada.Resultado.PENDIENTE]
    entregados = sum(p.sacos_entregados or 0 for p in paradas)
    quedan = settings.OPERACION["CAPACIDAD_SACOS"] - entregados
    for p in pendientes:
        p.sugeridos = min(p.sacos_planificados, max(quedan, 1))
    return {"ruta": ruta, "paradas": paradas, "pendientes": pendientes, "hechas": len(paradas) - len(pendientes),
            "motivos": servicios.MOTIVOS, "entregados": entregados, "quedan": quedan, **extra}


def _ruta_propia(peticion, ruta_id: int) -> Ruta:
    try:
        return servicios.ruta_de(ruta_id, peticion.user)
    except Ruta.DoesNotExist as error:
        raise Http404 from error


@exige(TERRENO)
@require_GET
def terreno(peticion, ruta_id: int):
    ruta = _ruta_propia(peticion, ruta_id)
    respuesta = render(peticion, "operacion/terreno.html", _contexto_terreno(ruta))
    respuesta[pwa.SIN_CONEXION] = "si" if ruta.estado == Ruta.Estado.EN_CURSO else "no"
    return respuesta


@exige(TERRENO)
@require_POST
def iniciar(peticion, ruta_id: int):
    _ruta_propia(peticion, ruta_id)
    try:
        servicios.iniciar(ruta_id, peticion.user)
    except ErrorDeNegocio as error:
        messages.error(peticion, str(error))
    return redirect("terreno", ruta_id=ruta_id)


def _registrar(formulario: ParadaForm, parada: Parada, actor) -> None:
    if not formulario.is_valid():
        raise ErrorDeNegocio(next(iter(formulario.errors.values()))[0])
    datos = formulario.cleaned_data
    servicios.registrar_parada(
        parada.pk, actor, entregada=datos["resultado"] == "entregada", sacos=datos["sacos"], foto=datos["foto"],
        motivo=datos["motivo"], envio=datos["envio"], ocurrida=datos["ocurrida"])


@exige(TERRENO)
@require_POST
def registrar(peticion, parada_id: int):
    """Envío normal del formulario, para navegadores sin JavaScript."""
    parada = get_object_or_404(Parada, pk=parada_id, ruta__responsable=peticion.user)
    try:
        _registrar(ParadaForm(peticion.POST, peticion.FILES), parada, peticion.user)
    except Conflicto as conflicto:
        messages.info(peticion, str(conflicto))
    except ErrorDeNegocio as error:
        contexto = _contexto_terreno(_ruta_propia(peticion, parada.ruta_id), error=str(error), con_error=parada.pk,
                                     enviado=peticion.POST)
        return render(peticion, "operacion/terreno.html", contexto, status=422)
    return redirect("terreno", ruta_id=parada.ruta_id)


@require_POST
def sincronizar(peticion, parada_id: int):
    """Entrega guardada en el teléfono. Responde 401, 409 o 422 para que la cola sepa si reintentar o avisar."""
    if not peticion.user.is_authenticated:
        return JsonResponse({"mensaje": "Entra de nuevo para enviar lo pendiente."}, status=401)
    formulario = ParadaForm(peticion.POST, peticion.FILES)
    if formulario.data.get("usuario", str(peticion.user.pk)) != str(peticion.user.pk):
        # Teléfono compartido: la entrega es de otra persona y debe esperar a que esa persona entre.
        return JsonResponse({"mensaje": "Esta entrega es de otra persona."}, status=401)
    parada = Parada.objects.filter(pk=parada_id, ruta__responsable=peticion.user).first()
    if parada is None or not tiene(peticion.user, TERRENO):
        return JsonResponse({"mensaje": "Esta parada ya no está a tu cargo."}, status=404)
    try:
        _registrar(formulario, parada, peticion.user)
    except Conflicto as conflicto:
        return JsonResponse({"mensaje": str(conflicto)}, status=409)
    except ErrorDeNegocio as error:
        return JsonResponse({"mensaje": str(error)}, status=422)
    # El teléfono borra su copia solo si reconoce aquí su propio envío.
    return JsonResponse({"envio": str(formulario.cleaned_data["envio"])})


@login_required
@require_GET
def foto(peticion, parada_id: int):
    """La foto muestra un domicilio: solo la oficina o la persona responsable de esa ruta."""
    parada = get_object_or_404(Parada.objects.select_related("ruta").exclude(foto=""), pk=parada_id)
    if not tiene(peticion.user, GESTION) and parada.ruta.responsable_id != peticion.user.pk:
        raise Http404
    return FileResponse(parada.foto.open("rb"), content_type="image/jpeg")


@require_GET
def salud(peticion):
    Solicitud.objects.exists()
    return render(peticion, "operacion/salud.txt", content_type="text/plain")
