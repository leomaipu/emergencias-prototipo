// Trabajador de Emergencias, versión __VERSION__.
// Guarda la interfaz y, solo si el servidor lo autoriza con X-Sin-Conexion, las rutas de quien está en terreno.
const INTERFAZ = "interfaz-__VERSION__";
const RUTAS = "rutas";
const ARCHIVOS = {{ archivos|safe }};
const VIGENCIA = {{ horas }} * 3600 * 1000;
const ESPERA = 4000;  // con señal muy débil, mejor mostrar lo guardado que una pantalla en blanco

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(INTERFAZ).then((c) => c.addAll(ARCHIVOS)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(limpiarRutas().then(limpiarInterfaces).then(() => self.clients.claim()));
});

const DESAJUSTE = 5 * 60 * 1000;  // si el reloj retrocede más que esto, la edad ya no es confiable
const vigente = (pagina) => {
  const edad = Date.now() - Number(pagina.headers.get("X-Guardada"));
  return edad > -DESAJUSTE && edad < VIGENCIA;
};

// Borra las rutas vencidas y devuelve el contenido de las que quedan.
async function limpiarRutas() {
  const rutas = await caches.open(RUTAS);
  const paginas = [];
  for (const clave of await rutas.keys()) {
    const pagina = await rutas.match(clave);
    if (!pagina) continue;
    if (vigente(pagina)) paginas.push(await pagina.text());
    else await rutas.delete(clave);
  }
  return paginas;
}

// Solo al activarse una versión: borra las interfaces anteriores que ninguna ruta guardada necesite.
// Nunca al navegar: el trabajador anterior borraría la que se está instalando.
async function limpiarInterfaces(paginas) {
  if (self.registration.installing) return;
  for (const nombre of await caches.keys()) {
    if ([INTERFAZ, RUTAS].includes(nombre)) continue;
    const archivos = (await (await caches.open(nombre)).keys()).map((r) => new URL(r.url).pathname);
    const propios = archivos.filter((a) => a.startsWith("/static/") && !ARCHIVOS.includes(a));
    if (!paginas.some((html) => propios.some((a) => html.includes(a)))) await caches.delete(nombre);
  }
}

async function guardada(ruta) {
  const pagina = await (await caches.open(RUTAS)).match(ruta);
  return pagina && vigente(pagina) ? pagina : undefined;
}

const respaldo = async (ruta) => (await guardada(ruta)) ?? (ruta === "/" ? guardada("/mis-rutas/") : undefined);

let sesion = 0;  // cambia al entrar o salir: lo pedido antes ya no se guarda

// Se guarda con la hora de este teléfono, que es la misma con que se mide el vencimiento.
async function guardar(cache, ruta, respuesta) {
  const cabeceras = new Headers(respuesta.headers);
  cabeceras.set("X-Guardada", Date.now());
  await cache.put(ruta, new Response(await respuesta.blob(), { headers: cabeceras }));
}

// Solo nuestro servidor, con X-Sin-Conexion, cambia lo guardado: un error pasajero o una página ajena no lo borran.
async function pedir(peticion, ruta) {
  const alPartir = sesion;
  const respuesta = await fetch(peticion);
  const copia = respuesta.clone();
  const permiso = respuesta.headers.get("X-Sin-Conexion");
  const guardado = (async () => {
    const cache = await caches.open(RUTAS);
    if (respuesta.ok && permiso === "si" && alPartir === sesion) await guardar(cache, ruta, copia);
    if (permiso === "no" || alPartir !== sesion) await cache.delete(ruta);
  })();
  await guardado.catch(() => {});  // sin espacio para la copia, la página igual se muestra
  return respuesta;
}

async function navegar(evento, ruta) {
  const red = pedir(evento.request, ruta);
  evento.waitUntil(red.catch(() => {}).then(limpiarRutas));
  const espera = new Promise((listo) => setTimeout(listo, ESPERA)).then(() => guardada(ruta));
  try {
    const respuesta = (await Promise.race([red, espera])) ?? await red;
    return respuesta.status >= 500 ? (await respaldo(ruta)) ?? respuesta : respuesta;
  } catch {
    return (await respaldo(ruta)) ?? caches.match("/sin-conexion/");
  }
}

async function archivo(peticion) {
  const guardado = await caches.match(peticion);
  if (guardado) return guardado;
  const respuesta = await fetch(peticion);
  if (respuesta.ok && ARCHIVOS.includes(new URL(peticion.url).pathname)) await (await caches.open(INTERFAZ)).put(peticion, respuesta.clone());
  return respuesta;
}

// Entrar o salir de verdad (el servidor redirige) borra las rutas: teléfono compartido.
async function cambiarSesion(peticion) {
  try {
    const respuesta = await fetch(peticion);
    if (respuesta.type === "opaqueredirect" || respuesta.redirected) {
      sesion += 1;
      await caches.delete(RUTAS);
    }
    return respuesta;
  } catch {
    return caches.match("/sin-conexion/");
  }
}

self.addEventListener("fetch", (e) => {
  const { method, mode, url } = e.request;
  const { origin, pathname } = new URL(url);
  if (origin !== location.origin) return;
  if (method === "POST" && ["/salir/", "/entrar/"].includes(pathname)) {
    e.respondWith(cambiarSesion(e.request));
  } else if (method === "GET" && mode === "navigate") {
    e.respondWith(navegar(e, pathname));
  } else if (method === "GET" && pathname.startsWith("/static/")) {
    e.respondWith(archivo(e.request));
  }
});
