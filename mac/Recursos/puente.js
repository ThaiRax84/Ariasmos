(function () {
  "use strict";
  var manejadores = window.webkit && window.webkit.messageHandlers;
  if (!manejadores) {
    return;
  }
  var imprimir = manejadores.ariasmosImprimir;
  if (imprimir) {
    window.print = function () {
      imprimir.postMessage("imprimir");
    };
  }
  var puente = manejadores.ariasmos;
  if (!puente) {
    return;
  }
  var oyentes = [];
  var webview = Object.freeze({
    postMessage: function (mensaje) {
      puente.postMessage(JSON.stringify(mensaje));
    },
    addEventListener: function (tipo, oyente) {
      if (tipo === "message" && typeof oyente === "function" && oyentes.indexOf(oyente) < 0) {
        oyentes.push(oyente);
      }
    },
    removeEventListener: function (tipo, oyente) {
      var posicion = oyentes.indexOf(oyente);
      if (tipo === "message" && posicion >= 0) {
        oyentes.splice(posicion, 1);
      }
    }
  });
  Object.defineProperty(window, "chrome", {
    value: Object.freeze({ webview: webview }),
    writable: false,
    configurable: false
  });
  Object.defineProperty(window, "__ariasmosEntregar", {
    value: function (datos) {
      oyentes.slice().forEach(function (oyente) {
        try {
          oyente({ data: datos });
        } catch (error) {
          setTimeout(function () {
            throw error;
          });
        }
      });
    },
    writable: false,
    configurable: false
  });
})();
