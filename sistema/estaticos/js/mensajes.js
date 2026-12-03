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

  function copiarSiHay(direccion) {
    if (!direccion) { return Promise.resolve(true); }
    return copiar(direccion).then(function () { return true; }, function () { return false; });
  }

  function abrirEnEscritorio(enlace) {
    return new Promise(function (resolver) { window.Ariasmos.abrirWhatsapp(enlace, resolver); });
  }

  function abrir(enlace, pestana) {
    if (!enlace) {
      if (pestana) { pestana.close(); }
      return Promise.resolve(false);
    }
    if (enEscritorio()) { return abrirEnEscritorio(enlace); }
    if (pestana) {
      pestana.location.href = enlace;
      return Promise.resolve(true);
    }
    return Promise.resolve(!!window.open(enlace, "_blank", "noopener"));
  }

  function reservarPestana() {
    if (enEscritorio()) { return null; }
    var pestana = window.open("about:blank", "_blank");
    if (pestana) { pestana.opener = null; }
    return pestana;
  }

  function ventanaDe(elemento) {
    return elemento.closest("[data-ventana]");
  }

  function mostrar(elementos, visible) {
    Array.prototype.forEach.call(elementos, function (elemento) { elemento.hidden = !visible; });
  }

  function marcarCopia(ventana, copiada) {
    var titulo = ventana.querySelector("[data-titulo]");
    if (copiada && titulo && titulo.hasAttribute("data-copiado")) { titulo.textContent = titulo.getAttribute("data-copiado"); }
    mostrar(ventana.querySelectorAll("[data-aviso-copia]"), !copiada);
    mostrar(ventana.querySelectorAll("[data-descargar]"), !copiada);
  }

  function marcarApertura(ventana, abierta) {
    var linea = ventana.querySelector("[data-linea]");
    if (linea) { linea.textContent = linea.getAttribute(abierta ? "data-copiado" : "data-fallo"); }
    if (!abierta) { mostrar(ventana.querySelectorAll("[data-descargar]"), true); }
  }

  function pasarAJs(ventana) {
    mostrar(ventana.querySelectorAll("[data-sin-js], [data-descargar]"), false);
    mostrar(ventana.querySelectorAll("[data-copiar], [data-reabrir]"), true);
  }

  function mandar(ventana, pestana) {
    var imagen = ventana.getAttribute("data-imagen");
    var enlace = ventana.getAttribute("data-enlace");
    pasarAJs(ventana);
    var copiada, abierta;
    if (enEscritorio()) {
      copiada = copiarSiHay(imagen);
      abierta = copiada.then(function () { return abrir(enlace); });
    } else {
      abierta = abrir(enlace, pestana);
      copiada = copiarSiHay(imagen);
    }
    return Promise.all([copiada, abierta]).then(function (resultados) {
      marcarCopia(ventana, resultados[0]);
      marcarApertura(ventana, resultados[1]);
    });
  }

  function copiarOtraVez(ventana) {
    copiarSiHay(ventana.getAttribute("data-imagen")).then(function (copiada) {
      marcarCopia(ventana, copiada);
    });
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

  function preparar(formulario, boton) {
    if (boton) { boton.disabled = true; }
    var pestana = reservarPestana();
    enviar(formulario).then(function (html) {
      var caja = poner(html);
      var ventana = caja.querySelector("[data-ventana]");
      cambio = true;
      if (ventana) { return mandar(ventana, pestana); }
      if (pestana) { pestana.close(); }
    }).catch(function () {
      if (pestana) { pestana.close(); }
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
      preparar(formulario, evento.submitter);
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
      abrir(ventana.getAttribute("data-enlace")).then(function (abierta) {
        marcarApertura(ventana, abierta);
      });
    } else if (objetivo.hasAttribute("data-copiar") && ventana) {
      evento.preventDefault();
      copiarOtraVez(ventana);
    }
  });
})();
