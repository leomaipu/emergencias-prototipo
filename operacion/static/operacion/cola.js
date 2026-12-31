// Cola de entregas en el teléfono (IndexedDB). Una por parada; se borra la foto apenas el servidor la recibe.
const Cola = (() => {
  const ALMACEN = "entregas";

  const abrir = () => new Promise((listo, falla) => {
    const pedido = indexedDB.open("emergencias", 1);
    pedido.onupgradeneeded = () => pedido.result.createObjectStore(ALMACEN, { keyPath: "parada" });
    pedido.onsuccess = () => listo(pedido.result);
    pedido.onerror = () => falla(pedido.error);
  });

  const operar = async (modo, accion) => {
    const base = await abrir();
    try {
      return await new Promise((listo, falla) => {
        const transaccion = base.transaction(ALMACEN, modo);
        const pedido = accion(transaccion.objectStore(ALMACEN));
        transaccion.oncomplete = () => listo(pedido.result);
        transaccion.onabort = () => falla(transaccion.error);  // aquí el motivo ya está disponible
      });
    } finally {
      base.close();
    }
  };

  const agregar = (entrega) => operar("readwrite", (a) => a.add(entrega));  // falla si la parada ya está en la cola
  const actualizar = (entrega) => operar("readwrite", (a) => a.put(entrega));
  const quitar = (parada) => operar("readwrite", (a) => a.delete(parada));
  const de = async (usuario) => (await operar("readonly", (a) => a.getAll()))
    .filter((e) => e.usuario === usuario).sort((a, b) => a.ocurrida.localeCompare(b.ocurrida));

  const galleta = (nombre) => document.cookie.split("; ").find((c) => c.startsWith(`${nombre}=`))?.slice(nombre.length + 1);

  const enviarUna = (entrega) => {
    const datos = new FormData();
    for (const campo of ["envio", "usuario", "ocurrida", "resultado", "sacos", "motivo"]) datos.set(campo, entrega[campo]);
    if (entrega.foto) datos.set("foto", entrega.foto, "entrega.jpg");
    return fetch(entrega.url, { method: "POST", body: datos, headers: { "X-CSRFToken": galleta("csrftoken") ?? "" } });
  };

  // Se cree solo en lo que dice nuestro servidor: una página ajena que responde 200 no confirma nada.
  const interpretar = async (entrega, respuesta) => {
    if ([401, 403].includes(respuesta.status)) return "sesion";
    const dicho = (await respuesta.json().catch(() => null)) ?? {};
    if (respuesta.ok && dicho.envio === entrega.envio) {
      await actualizar({ ...entrega, foto: null, direccion: "", estado: "enviada" });
      return "enviada";
    }
    if ([404, 409, 422].includes(respuesta.status) && dicho.mensaje) {
      await actualizar({ ...entrega, estado: "rechazada", mensaje: dicho.mensaje });
      return "rechazada";
    }
    return "falla";
  };

  // Devuelve "al-dia", "falla", "sin-senal" o "sesion". El candado evita que dos pestañas envíen a la vez.
  const enviar = (usuario) => navigator.locks.request("enviar-entregas", async () => {
    let final = "al-dia";
    for (const entrega of (await de(usuario)).filter((e) => e.estado === "pendiente")) {
      let respuesta;
      try {
        respuesta = await enviarUna(entrega);
      } catch {
        return "sin-senal";
      }
      const resultado = await interpretar(entrega, respuesta);
      if (resultado === "sesion") return resultado;
      if (resultado === "falla") final = resultado;  // las demás se intentan igual
    }
    return final;
  });

  return { agregar, quitar, de, enviar };
})();
