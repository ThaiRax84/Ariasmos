(function () {
  "use strict";

  var CABECERA = "X-Ariasmos-Fragmento";
  var PLAZO_MS = 5000;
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

  function copiarEnEscritorio(blob, plazo) {
    return aBase64(blob).then(function (datos) {
      return new Promise(function (resolver, rechazar) {
        window.Ariasmos.copiarImagen(datos, function (correcto, tarde) {
          if (tarde) {
            if (correcto) { plazo.alLlegarTarde.copia(); }
          } else if (correcto) {
            resolver();
          } else {
            rechazar(new Error("No se copió."));
          }
        }, plazo.resta());
      });
    });
  }

  function copiarEnNavegador(blob) {
    if (!navigator.clipboard || !window.ClipboardItem) { return Promise.reject(new Error("Sin portapapeles.")); }
    var pieza = {};
    pieza[blob.type] = blob;
    return navigator.clipboard.write([new ClipboardItem(pieza)]);
  }

  function copiar(direccion, plazo) {
    return traerImagen(direccion).then(function (blob) {
      return enEscritorio() ? copiarEnEscritorio(blob, plazo) : copiarEnNavegador(blob);
    });
  }

  function copiarSiHay(direccion, plazo) {
    if (!direccion) { return Promise.resolve(true); }
    return copiar(direccion, plazo).then(function () { return true; }, function () { return false; });
  }

  function abrirEnEscritorio(enlace, plazo) {
    return new Promise(function (resolver) {
      window.Ariasmos.abrirWhatsapp(enlace, function (abierta, tarde) {
        if (!tarde) {
          resolver(abierta);
        } else if (abierta) {
          plazo.alLlegarTarde.apertura();
        }
      }, plazo.resta());
    });
  }

  function abrirEnNavegador(enlace, pestana) {
    if (enlace.indexOf("whatsapp://") === 0) {
      if (pestana) { pestana.close(); }
      window.location.href = enlace;
      return true;
    }
    var destino = pestana || window.open("about:blank", "_blank");
    if (!destino) { return false; }
    destino.opener = null;
    destino.location.href = enlace;
    return true;
  }

  function abrir(enlace, pestana, plazo) {
    if (!enlace) {
      if (pestana) { pestana.close(); }
      return Promise.resolve(false);
    }
    if (enEscritorio()) { return abrirEnEscritorio(enlace, plazo); }
    return Promise.resolve(abrirEnNavegador(enlace, pestana));
  }

  function reservarPestana() {
    return enEscritorio() ? null : window.open("about:blank", "_blank");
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

  function crearPlazo(ventana) {
    var limite = Date.now() + PLAZO_MS;
    return {
      resta: function () { return Math.max(0, limite - Date.now()); },
      alLlegarTarde: {
        copia: function () { marcarCopia(ventana, true); },
        apertura: function () { marcarApertura(ventana, true); }
      }
    };
  }

  function ocupar(ventana, ocupada) {
    if (ocupada) { ventana.setAttribute("data-ocupada", ""); } else { ventana.removeAttribute("data-ocupada"); }
    Array.prototype.forEach.call(ventana.querySelectorAll("[data-abrir], [data-copiar]"), function (elemento) {
      if (ocupada) { elemento.setAttribute("aria-disabled", "true"); } else { elemento.removeAttribute("aria-disabled"); }
    });
  }

  function mandar(ventana, pestana) {
    var imagen = ventana.getAttribute("data-imagen");
    var enlace = ventana.getAttribute("data-enlace");
    var plazo = crearPlazo(ventana);
    pasarAJs(ventana);
    ocupar(ventana, true);
    var copiada, abierta;
    if (enEscritorio()) {
      copiada = copiarSiHay(imagen, plazo);
      abierta = copiada.then(function () { return abrir(enlace, null, plazo); });
    } else {
      abierta = abrir(enlace, pestana, plazo);
      copiada = copiarSiHay(imagen, plazo);
    }
    return Promise.all([copiada, abierta]).then(function (resultados) {
      marcarCopia(ventana, resultados[0]);
      marcarApertura(ventana, resultados[1]);
      ocupar(ventana, false);
    });
  }

  function copiarOtraVez(ventana) {
    var plazo = crearPlazo(ventana);
    ocupar(ventana, true);
    copiarSiHay(ventana.getAttribute("data-imagen"), plazo).then(function (copiada) {
      marcarCopia(ventana, copiada);
      ocupar(ventana, false);
    });
  }

  function abrirOtraVez(ventana) {
    ocupar(ventana, true);
    abrir(ventana.getAttribute("data-enlace"), null, crearPlazo(ventana)).then(function (abierta) {
      marcarApertura(ventana, abierta);
      ocupar(ventana, false);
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
    } else if (ventana && !objetivo.hasAttribute("data-cerrar-ventana")) {
      evento.preventDefault();
      if (ventana.hasAttribute("data-ocupada")) { return; }
      if (objetivo.hasAttribute("data-mandar")) {
        mandar(ventana);
      } else if (objetivo.hasAttribute("data-abrir")) {
        abrirOtraVez(ventana);
      } else {
        copiarOtraVez(ventana);
      }
    }
  });
})();
