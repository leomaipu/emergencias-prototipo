// Instala la aplicación, imprime la orden y avisa cuando HTMX no logra cargar algo.
(() => {
  navigator.serviceWorker?.register("/sw.js");
  const imprimir = document.querySelector("[data-imprimir]");
  if (imprimir) {
    imprimir.hidden = false;
    imprimir.addEventListener("click", () => print());
  }
  const aviso = document.getElementById("fallo");
  const mostrar = (texto) => { aviso.textContent = texto; aviso.hidden = false; };
  document.addEventListener("htmx:beforeRequest", () => { aviso.hidden = true; });
  document.addEventListener("htmx:sendError", () => mostrar("No hay señal. Vuelve a intentar."));
  document.addEventListener("htmx:responseError", () => mostrar("El sistema falló. Actualiza la página."));
})();
