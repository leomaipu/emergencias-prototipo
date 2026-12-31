# Emergencias Maipú — prototipo Django + HTMX

Demuestra que la entrega de sacos de arena puede funcionar **solo con software libre y sin servicios de pago**, en el
stack del departamento. Cubre el recorrido completo: el vecino pide, la oficina prioriza y arma rutas, terreno entrega
con foto. Es un prototipo: usa datos de ejemplo y no reemplaza todavía al sistema de la Universidad de Chile.

## Probarlo

Requiere Docker, el repositorio `gestion-emergencias-maipu` al lado y el grafo de calles.

```bash
cp .env.example .env      # completar las claves
docker compose up -d --build --wait
```

Abrir http://127.0.0.1:8090. Cuentas: `gestion`, `terreno1` y `terreno2`. La clave de las tres se ve con
`grep DEMO_CLAVE .env`. Tras cinco intentos fallidos, la cuenta espera 15 minutos.
Para borrar todo: `docker compose down -v`.

### Grafo de calles (una vez, unos minutos)

En la carpeta que se indicará en `CALLES`:

```bash
curl -fL -o chile.osm.pbf https://download.geofabrik.de/south-america/chile-latest.osm.pbf
osm() { docker run --rm -v "$PWD:/data:z" "$@"; }
osm debian:bookworm-slim sh -c "apt-get update -qq && apt-get install -yqq osmium-tool >/dev/null &&
  osmium extract -b -71.75,-34.30,-69.75,-32.90 /data/chile.osm.pbf -o /data/region.osm.pbf"
IMG=ghcr.io/project-osrm/osrm-backend:v5.27.1
osm $IMG osrm-extract -p /opt/car.lua /data/region.osm.pbf
osm $IMG osrm-partition /data/region.osrm
osm $IMG osrm-customize /data/region.osrm
```

También sirve la carpeta que genera `scripts/routing-data.mjs` del repositorio original.

## Seguridad y datos

Este repositorio es público: solo datos inventados, y ningún secreto ni dirección de servicios municipales. Todo eso va en
`.env`, que git ignora. CVE-2026-137940 de Pillow no tiene arreglo aún y no afecta: no se usa `ImageMath` ni se acepta TIFF.

## Cómo está hecho

| Carpeta | Contiene | Puede depender de |
| --- | --- | --- |
| `nucleo/` | Reglas y casos de uso, Python puro | nada (una prueba lo exige) |
| `adaptadores/` | Clientes del optimizador y de ArcGIS | `nucleo` |
| `operacion/` | Django: modelos, permisos, pantallas | los anteriores |
| `proyecto/` | Configuración por variables de entorno | — |

El optimizador Python del sistema original se reutiliza **sin cambios**, con VROOM y OSRM propios. Recibe
identificadores, coordenadas, barrio y riesgos: nunca nombre, teléfono ni dirección.

El JavaScript es HTMX 2 y cuatro archivos propios sin dependencias: avisos, cola, terreno y el trabajador de la PWA.
Trabajar sin señal es imposible sin él; todo se sirve desde aquí. No hay Node ni paso de compilación. La política de
contenido del navegador prohíbe cualquier origen externo y código en línea. Sin JavaScript también funciona.

## Terreno sin señal (PWA)

Con la ruta **iniciada**, la persona puede registrar todas las paradas sin conexión, cerrar la app y volver a abrirla.

1. Cada entrega se guarda primero en el teléfono (`cola.js`) y después se envía. Hay un solo camino, con o sin señal.
2. Cada entrega lleva un identificador. Si se perdió la respuesta, reenviarla no la duplica.
3. Se guardan dos horas: la de terreno (si es creíble) y la de llegada al servidor.
4. El teléfono borra la foto solo cuando el servidor confirma ese mismo identificador.
5. Si el servidor rechaza una entrega, la persona ve el motivo en cualquier pantalla de terreno y decide si la borra.

**Datos en el teléfono:** solo la ruta en curso (dirección, nombre, teléfono y si vive una persona electrodependiente o con
movilidad reducida, que son datos de salud), hasta 12 horas (`HORAS_SIN_CONEXION`). Se
borra al abrir la ruta terminada, al salir (necesita señal) o si entra otra persona. Lo vencido se borra al volver a abrir
la app, no antes. Las entregas sin enviar se conservan, con dirección y foto, hasta que vuelva a entrar quien las hizo. Si la sesión vence, la ruta sigue visible en ese teléfono hasta cumplir las 12 horas: así nadie queda
sin direcciones por falta de señal. Conviene que los teléfonos municipales tengan bloqueo de pantalla.

**iPhone:** Safari y la app instalada no comparten lo guardado, y el sistema puede borrar datos de sitios sin uso. Instalar la
app antes de iniciar la primera ruta. Falta probarlo en un iPhone real.

**Límites:** aprobar e iniciar la ruta necesitan señal. El envío ocurre con la app abierta. Para instalarla en un teléfono
hace falta HTTPS: en `127.0.0.1` solo se prueba en este equipo.

## Solicitudes repetidas

La bandeja marca **«Posible repetida»** cuando dos solicitudes tienen la misma dirección completa y se pidieron con 7 días o
menos de diferencia. El sistema solo sugiere; en la ficha, una persona de la oficina decide:

- **Es la misma:** queda una sola entrega, con los riesgos de ambas. Se puede deshacer.
- **Son distintas:** no se vuelve a preguntar. Ocurre cuando en una casa viven varias familias.

El teléfono igual aumenta la confianza, pero no es requisito. La cercanía no se usa: vecinos de un edificio no son
repetidos. Mientras nadie decida, no se pueden planificar juntas.

## Orden de servicio

Al aprobar una ruta se elige responsable y vehículo, y pasa a ser una orden con folio (`OS-0001`). La orden conserva la
prioridad y sus razones tal como estaban ese día, se imprime o guarda como PDF y **nunca se borra**. Antes de salir se
puede cambiar la cuadrilla o cancelar con un motivo: las solicitudes vuelven a la bandeja. Los vehículos se administran en
`/admin/`.

## Conexiones opcionales

Ambas vienen apagadas. Se configuran con `cp .env.servicios.example .env.servicios`; el archivo explica cada variable.

**Importar desde ArcGIS.** Aparece el botón «Traer solicitudes nuevas» en la bandeja. Para una tarea programada:
`docker compose exec web python manage.py importar_solicitudes` (termina con error si alguna fuente falla o si hay registros por revisar).

- Exige credencial: sin ella no consulta, aunque la capa responda a cualquiera. Solo pide los campos configurados.
- Repetirla no duplica. Solo actualiza solicitudes pendientes; lo que ya está en una orden o decidió una persona no cambia.
- Nada se descarta en silencio: la pantalla dice cuántos registros no se pudieron leer, son anteriores a la fecha
  configurada o piden otra cosa. Ante un riesgo con respuesta desconocida, se asume que existe. Si el punto falta o cae fuera de la comuna, usa el centro del
  barrio y lo marca como aproximado.

**Ingresar con la cuenta de red.** Usa la librería [`ingreso-directorio`](https://github.com/leomaipu/ingreso-directorio).
La CA del dominio va en `certificados/`. Quien entra por primera vez no ve nada hasta que se le asigna el grupo `gestion` o
`terreno` en `/admin/`. Las cuentas locales siguen sirviendo si el directorio no responde. Si Valkey cae, no se consulta al
directorio: sin tope de intentos se podría bloquear la cuenta de Windows de una persona.

## Pruebas

```bash
docker network create emergencias-pruebas
docker run -d --rm --name ep-bd --network emergencias-pruebas -e POSTGRES_PASSWORD=pruebas postgres:18-alpine
docker run -d --rm --name ep-valkey --network emergencias-pruebas valkey/valkey:8.1.10-alpine
docker run --rm --network emergencias-pruebas -v "$PWD:/app:z" -w /app \
  -e DJANGO_SECRET_KEY=solo-pruebas -e POSTGRES_HOST=ep-bd -e POSTGRES_USER=postgres -e POSTGRES_PASSWORD=pruebas \
  -e POSTGRES_DB=postgres -e VALKEY_URL=redis://ep-valkey:6379/0 python:3.13-slim \
  sh -c "pip install -q --require-hashes -r requirements-dev.txt && ruff check . && python -m pytest --cov"
docker stop ep-bd ep-valkey; docker network rm emergencias-pruebas
```

Las pruebas con directorio encendido se saltan si no hay uno. Para correrlas, levantar el Samba de
`ingreso-directorio/pruebas/samba-ad` en la misma red, definir las variables `DIRECTORIO_*` (con
`DIRECTORIO_MAX_FALLOS_POR_CUENTA=1`) y ejecutar solo
`pytest pruebas/test_ingreso.py`.

## Qué falta para producción

- Credencial de las capas de ArcGIS y prueba contra ellas: hasta ahora solo se probó con respuestas inventadas.
- Cuenta de servicio y grupo en el Active Directory municipal: hasta ahora solo se probó con uno de pruebas.
- Traspasar una ruta ya iniciada a otra persona. Hoy solo se cambia la cuadrilla antes de salir.
- Detrás de HAProxy, `PROXIES_DE_CONFIANZA=1`; con 0, todos los vecinos compartirían el mismo tope de solicitudes.
- Vigilar «Valkey no responde» en los registros: si cae, la app sigue atendiendo, pero sin topes de intentos.
- Ajustar la bandeja con texto al 200 % en pantallas de 320 px (desborda 48 px).
- PgBouncer y base de datos en su contenedor aparte, según la regla del departamento. El código ya es compatible.
- Ubicar la dirección exacta: hoy usa el centro del barrio y lo marca «por confirmar».
- Aviso al vecino por correo (`maipu-correo`).
- Probar «Abrir en mapas» en iPhone (usa enlaces `geo:`) y la app con lector de pantalla y teléfonos reales.
- Plazo de conservación de datos y fotos, errores a GlitchTip, respaldo.

## Licencia

Apache-2.0 (`LICENSE`, `NOTICE`). © 2026 Municipalidad de Maipú – DITEC. `NOTICE` detalla las obras de terceros. La licencia
no cubre el logotipo municipal ni el sistema original de la Universidad de Chile, que no está en este repositorio.
