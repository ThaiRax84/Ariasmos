(function () {
  "use strict";

  var CABECERA = "X-Ariasmos-Fragmento";
  var dialogo = null;
  var cambio = false;

  function enEscritorio() {
    return !!(window.Ariasmos && window.Ariasmos.enPrincipal());
  }

  function aBase64(blob) {
    return new Promise(function (resolver, rechazar) {
      var lector = new FileReader();
      lector.onload = function () { resolver(String(lector.result).split(",")[1]); };
      lector.onerror = function () { rechazar(new Error("No se pudo leer la imagen.")); };
      lector.readAsDataURL(blob);
    });
  }

  function traerImagen(direccion) {
    return fetch(direccion, { credentials: "same-origin" }).then(function (respuesta) {
      if (!respuesta.ok) { throw new Error("Sin imagen."); }
      return respuesta.blob();
    });
  }

  function copiarEnEscritorio(blob) {
    return aBase64(blob).then(function (datos) {
      return new Promise(function (resolver, rechazar) {
        window.Ariasmos.copiarImagen(datos, function (correcto) {
          if (correcto) { resolver(); } else { rechazar(new Error("No se copió.")); }
        });
      });
    });
  }

  function copiarEnNavegador(blob) {
    if (!navigator.clipboard || !window.ClipboardItem) { return Promise.reject(new Error("Sin portapapeles.")); }
    var pieza = {};
    pieza[blob.type] = blob;
    return navigator.clipboard.write([new ClipboardItem(pieza)]);
  }

  function copiar(direccion) {
    return traerImagen(direccion).then(function (blob) {
      return enEscritorio() ? copiarEnEscritorio(blob) : copiarEnNavegador(blob);
    });
  }

  function abrir(enlace) {
    if (!enlace) { return; }
    if (enEscritorio()) {
      window.Ariasmos.abrirWhatsapp(enlace, function () {});
      return;
    }
    window.open(enlace, "_blank", "noopener");
  }

  function ventanaDe(elemento) {
    return elemento.closest("[data-ventana]");
  }

  function mostrar(elementos, visible) {
    Array.prototype.forEach.call(elementos, function (elemento) { elemento.hidden = !visible; });
  }

  function marcarCopiado(ventana, correcto) {
    var titulo = ventana.querySelector("[data-titulo]");
    var linea = ventana.querySelector("[data-linea]");
    if (correcto && titulo) { titulo.textContent = titulo.getAttribute("data-copiado"); }
    if (linea) { linea.textContent = linea.getAttribute("data-copiado"); }
    mostrar(ventana.querySelectorAll("[data-aviso-copia]"), !correcto);
    mostrar(ventana.querySelectorAll("[data-descargar]"), !correcto);
  }

  function pasarAJs(ventana) {
    mostrar(ventana.querySelectorAll("[data-sin-js]"), false);
    mostrar(ventana.querySelectorAll("[data-copiar], [data-reabrir]"), true);
  }

  function mandar(ventana) {
    var imagen = ventana.getAttribute("data-imagen");
    var enlace = ventana.getAttribute("data-enlace");
    pasarAJs(ventana);
    var copiada = imagen ? copiar(imagen) : Promise.resolve();
    return copiada.then(function () { return true; }, function () { return false; }).then(function (correcto) {
      marcarCopiado(ventana, correcto);
      abrir(enlace);
    });
  }

  function copiarOtraVez(ventana) {
    copiar(ventana.getAttribute("data-imagen")).then(
      function () { marcarCopiado(ventana, true); },
      function () { marcarCopiado(ventana, false); }
    );
  }

  function cerrar() {
    if (dialogo && dialogo.open) { dialogo.close(); }
  }

  function crearDialogo() {
    dialogo = document.createElement("dialog");
    dialogo.className = "dialogo ventana-velo";
    dialogo.setAttribute("aria-label", "Mandar por WhatsApp");
    var caja = document.createElement("div");
    caja.className = "dialogo-caja";
    dialogo.appendChild(caja);
    dialogo.addEventListener("close", function () {
      if (cambio) { window.location.reload(); }
    });
    document.body.appendChild(dialogo);
  }

  function poner(html) {
    if (!dialogo) { crearDialogo(); }
    var caja = dialogo.firstElementChild;
    var documento = new DOMParser().parseFromString(html, "text/html");
    while (caja.firstChild) { caja.removeChild(caja.firstChild); }
    Array.prototype.forEach.call(documento.body.childNodes, function (nodo) { caja.appendChild(document.importNode(nodo, true)); });
    if (!dialogo.open) { dialogo.showModal(); }
    return caja;
  }

  function avisarError(mensaje) {
    var texto = document.createElement("p");
    texto.textContent = mensaje;
    var caja = poner("");
    caja.appendChild(texto);
  }

  function enviar(formulario) {
    return fetch(formulario.action, {
      method: "POST",
      body: new FormData(formulario),
      credentials: "same-origin",
      headers: (function () { var cabeceras = {}; cabeceras[CABECERA] = "1"; return cabeceras; })()
    }).then(function (respuesta) {
      if (!respuesta.ok) { throw new Error("Respuesta " + respuesta.status); }
      return respuesta.text();
    });
  }

  function preparar(formulario) {
    var boton = formulario.querySelector("button[type=submit]");
    if (boton) { boton.disabled = true; }
    enviar(formulario).then(function (html) {
      var caja = poner(html);
      var ventana = caja.querySelector("[data-ventana]");
      cambio = true;
      if (ventana) { return mandar(ventana); }
    }).catch(function () {
      avisarError("No se pudo preparar el mensaje. Intenta de nuevo.");
    }).then(function () {
      if (boton) { boton.disabled = false; }
    });
  }

  function accion(formulario) {
    enviar(formulario).then(function (html) {
      poner(html);
      cambio = true;
    }).catch(function () {
      avisarError("No se pudo guardar el cambio. Intenta de nuevo.");
    });
  }

  document.addEventListener("submit", function (evento) {
    var formulario = evento.target;
    if (!(formulario instanceof HTMLFormElement) || !window.fetch || !window.Promise) { return; }
    if (formulario.hasAttribute("data-preparar")) {
      evento.preventDefault();
      preparar(formulario);
    } else if (formulario.hasAttribute("data-ventana-accion") && dialogo && dialogo.contains(formulario)) {
      evento.preventDefault();
      accion(formulario);
    }
  });

  document.addEventListener("click", function (evento) {
    var objetivo = evento.target.closest ? evento.target.closest("[data-mandar], [data-abrir], [data-copiar], [data-cerrar-ventana]") : null;
    if (!objetivo) { return; }
    var ventana = ventanaDe(objetivo);
    if (objetivo.hasAttribute("data-cerrar-ventana") && dialogo && dialogo.contains(objetivo)) {
      evento.preventDefault();
      cerrar();
    } else if (objetivo.hasAttribute("data-mandar") && ventana) {
      evento.preventDefault();
      mandar(ventana);
    } else if (objetivo.hasAttribute("data-abrir") && ventana) {
      evento.preventDefault();
      abrir(ventana.getAttribute("data-enlace"));
    } else if (objetivo.hasAttribute("data-copiar") && ventana) {
      evento.preventDefault();
      copiarOtraVez(ventana);
    }
  });
})();
