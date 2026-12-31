// Terreno sin señal: cada entrega se guarda primero en el teléfono y después se envía.
// Sin JavaScript, el mismo formulario se envía de la forma normal.
(() => {
  const usuario = document.body.dataset.usuario;
  if (!usuario || !("indexedDB" in window) || !("locks" in navigator)) return;

  const LADO_FOTO = 1600;
  const CADA = 10000;  // el teléfono no siempre avisa que volvió la señal: se reintenta mientras quede algo
  const recorrido = document.getElementById("recorrido");
  const senal = document.getElementById("senal");
  class Aviso extends Error {}  // mensajes escritos para la persona
  const plural = (n, uno, varios) => `${n} ${n === 1 ? uno : varios}`;
  const tarjetas = () => [...(recorrido?.querySelectorAll("[data-parada]") ?? [])];
  const deEstaRuta = (entregas) => entregas.filter((e) => e.ruta === recorrido?.dataset.ruta);

  // --- Lo que se ve

  const avisar = (texto, tono = "") => {
    if (senal.textContent === texto && senal.hidden === !texto) return;  // no repetir al lector de pantalla
    senal.textContent = texto;
    senal.className = `senal ${tono}`;
    senal.hidden = !texto;
  };

  const marcarEnLista = (entrega) => {
    const fila = document.getElementById(`fila-${entrega.parada}`);
    if (!fila || entrega.estado === "rechazada") return;
    fila.className = entrega.resultado;
    const hecho = entrega.resultado === "entregada" ? plural(entrega.sacos, "saco entregado", "sacos entregados") : entrega.motivo;
    fila.querySelector("small").textContent = entrega.estado === "pendiente" ? `${hecho} · en el teléfono` : hecho;
  };

  const pintarRechazos = (rechazadas) => {
    const lugar = document.getElementById("rechazos");
    lugar.replaceChildren(...rechazadas.map((entrega) => {
      const aviso = document.createElement("div");
      aviso.className = "aviso error";
      const texto = document.createElement("p");
      texto.textContent = `${entrega.direccion}: no se guardó. ${entrega.mensaje} Si la borras, se pierde también la foto.`;
      const boton = document.createElement("button");
      boton.type = "button";
      boton.textContent = tarjetas().some((t) => t.dataset.parada === entrega.parada) ? "Borrar y volver a registrar" : "Borrar del teléfono";
      boton.addEventListener("click", async () => { await Cola.quitar(entrega.parada); location.reload(); });
      aviso.append(texto, boton);
      return aviso;
    }));
  };

  const pintar = async () => {
    const todas = await Cola.de(usuario);
    pintarRechazos(todas.filter((e) => e.estado === "rechazada"));
    if (recorrido?.dataset.enCurso) pintarRecorrido(deEstaRuta(todas));
  };

  const pintarRecorrido = (entregas) => {
    const hechas = entregas.filter((e) => e.estado !== "rechazada");
    const enCola = new Set(entregas.map((e) => e.parada));
    entregas.forEach(marcarEnLista);

    const visibles = tarjetas().filter((t) => !enCola.has(t.dataset.parada));
    tarjetas().forEach((t) => { t.hidden = t !== visibles[0]; });
    document.getElementById("todo-registrado").hidden = visibles.length > 0;

    const nuevas = hechas.filter((e) => tarjetas().some((t) => t.dataset.parada === e.parada));
    const listas = Number(recorrido.dataset.hechas) + nuevas.length;
    const sacos = nuevas.reduce((suma, e) => suma + (Number(e.sacos) || 0), 0);
    recorrido.dataset.quedanAhora = Number(recorrido.dataset.quedan) - sacos;
    document.getElementById("avance").textContent = `${listas} de ${recorrido.dataset.total} paradas listas · `
      + `${Number(recorrido.dataset.entregados) + sacos} sacos entregados`;
    recorrido.querySelector("progress").value = listas;
  };

  // --- Enviar

  const sincronizar = async ({ reintento = false } = {}) => {
    const pendientes = (await Cola.de(usuario)).filter((e) => e.estado === "pendiente");
    if (!pendientes.length) {
      if (!reintento) avisar(navigator.onLine ? "" : "Sin señal. Puedes seguir registrando.");
      return;
    }
    if (!reintento) avisar(`Enviando ${plural(pendientes.length, "entrega", "entregas")}…`);
    const resultado = await Cola.enviar(usuario);
    const cola = await Cola.de(usuario);
    const quedan = cola.filter((e) => e.estado === "pendiente").length;
    const rechazadas = cola.filter((e) => e.estado === "rechazada").length;
    await pintar();
    if (resultado === "al-dia" && rechazadas) {
      avisar(`${plural(rechazadas, "entrega no se guardó", "entregas no se guardaron")}. Revisa el aviso.`, "ojo");
    } else if (resultado === "al-dia") {
      avisar("Todo enviado.", "bien");
      if (recorrido && !document.getElementById("todo-registrado")?.hidden) location.reload();
    } else if (resultado === "falla") {
      avisar(`El sistema falló. ${plural(quedan, "entrega sigue", "entregas siguen")} en el teléfono; se volverá a intentar.`, "ojo");
    } else if (resultado === "sesion") {
      avisar(`Tu sesión venció. Entra de nuevo para enviar ${plural(quedan, "entrega", "entregas")}; siguen en el teléfono.`, "ojo");
    } else {
      avisar(`Sin señal. ${plural(quedan, "entrega guardada", "entregas guardadas")} en el teléfono. Se envía solo cuando vuelva.`, "ojo");
    }
  };

  // --- Registrar

  const achicar = async (archivo) => {
    const imagen = await createImageBitmap(archivo, { imageOrientation: "from-image" });
    const escala = Math.min(1, LADO_FOTO / Math.max(imagen.width, imagen.height));
    const lienzo = document.createElement("canvas");
    lienzo.width = Math.round(imagen.width * escala);
    lienzo.height = Math.round(imagen.height * escala);
    lienzo.getContext("2d").drawImage(imagen, 0, 0, lienzo.width, lienzo.height);
    imagen.close();
    return new Promise((listo, falla) => lienzo.toBlob((b) => (b ? listo(b) : falla(new Error("foto"))), "image/jpeg", 0.82));
  };

  const revisar = (datos) => {
    const quedan = Number(recorrido.dataset.quedanAhora);
    if (!datos.resultado) return "Indica si entregaste o no.";
    if (datos.resultado === "no_entregada") return datos.motivo ? "" : "Elige el motivo por el que no se pudo entregar.";
    if (quedan < 1) return "Ya registraste toda la carga del vehículo. Revisa las paradas anteriores.";
    if (!(Number.isInteger(datos.sacos) && datos.sacos >= 1 && datos.sacos <= quedan)) return `Indica cuántos sacos entregaste (entre 1 y ${quedan}).`;
    return datos.archivo?.size ? "" : "Agrega una foto de la entrega.";
  };

  const registrar = async (tarjeta, formulario) => {
    const campos = new FormData(formulario);
    const entregada = campos.get("resultado") === "entregada";
    const datos = { resultado: campos.get("resultado"), motivo: entregada ? "" : campos.get("motivo"),
      sacos: entregada ? Number(campos.get("sacos")) : "", archivo: entregada ? campos.get("foto") : null };
    const problema = revisar(datos);
    if (problema) throw new Aviso(problema);
    let foto = null;
    if (entregada) foto = await achicar(datos.archivo).catch(() => { throw new Aviso("No pudimos leer esa foto. Toma otra."); });
    await Cola.agregar({ parada: tarjeta.dataset.parada, ruta: recorrido.dataset.ruta, usuario, url: tarjeta.dataset.url,
      direccion: tarjeta.dataset.direccion, envio: crypto.randomUUID(), ocurrida: new Date().toISOString(), estado: "pendiente",
      resultado: datos.resultado, motivo: datos.motivo, sacos: datos.sacos, foto });
  };

  const alEnviar = async (evento) => {
    const tarjeta = evento.target.closest("[data-parada]");
    if (!tarjeta) return;
    evento.preventDefault();
    const boton = evento.target.querySelector("button");
    const error = evento.target.querySelector(".aviso");
    const rotulo = boton.textContent;
    boton.disabled = true;
    boton.textContent = "Guardando…";
    error.hidden = true;
    try {
      await registrar(tarjeta, evento.target);
      navigator.storage?.persist?.();
      await pintar();
      scrollTo({ top: 0 });
      recorrido.querySelector("[data-parada]:not([hidden]) h2, #todo-registrado:not([hidden]) h2")?.focus();
      await sincronizar();
    } catch (problema) {
      if (problema instanceof Aviso) error.textContent = problema.message;
      else if (problema?.name === "ConstraintError") error.textContent = "Ya registraste esta parada en otra ventana. Actualiza la página.";
      else error.textContent = "El teléfono no pudo guardarla. Libera espacio y vuelve a intentar.";
      error.hidden = false;
      error.focus();
    } finally {
      boton.disabled = false;
      boton.textContent = rotulo;
    }
  };

  // Lo enviado se olvida solo cuando la ruta terminó. Antes, una copia antigua de la ruta podría mostrarlo pendiente y
  // mandar a la persona de vuelta a una casa atendida. Ya no lleva foto ni dirección.
  const olvidar = async () => {
    if (!recorrido || recorrido.dataset.enCurso) return;
    for (const e of deEstaRuta(await Cola.de(usuario))) if (e.estado === "enviada") await Cola.quitar(e.parada);
  };

  recorrido?.addEventListener("submit", alEnviar);
  addEventListener("online", () => sincronizar());
  addEventListener("offline", () => sincronizar());
  document.addEventListener("visibilitychange", () => { if (!document.hidden) sincronizar(); });
  setInterval(() => sincronizar({ reintento: true }), CADA);
  olvidar().then(pintar).then(() => sincronizar());
})();
