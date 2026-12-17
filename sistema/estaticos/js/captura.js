(function () {
  var ALFABETO_CODIGO = "ABCDEFGHJKMNPQRSTUVWXYZ23456789-";

  function soloDigitos(texto) {
    return texto.replace(/[^0-9]/g, "");
  }

  var CARACTERES = { dinero: /^[0-9.,]*$/, porcentaje: /^[0-9.,]*$/, entero: /^[0-9]*$/ };
  var COMAS_RARAS = /[\uFF0C\u066B\u201A\u3001\u060C\uFE50\uFE51\uFF64]/g;
  var MONEDA_INICIAL = /^(RD\$|US\$|S\/|\$|\u20AC|\u20A1|Q)(?=[0-9])/;
  var MONEDA_FINAL = /(?<=[0-9])(MXN|USD|EUR|COP|PEN|CLP|ARS|GTQ|CRC|DOP)$/i;
  var MILES = /^\d{1,3}(,\d{3})+$/;
  var MILES_CON_DECIMALES = /^\d{1,3}(,\d{3})+(\.\d{1,2})?$/;
  var COMA_DECIMAL = /^\d+,\d{1,2}$/;
  var SOLO_PUNTO = /^\d+\.?\d*$/;
  var SEGUNDO_PUNTO = /\..*\./;
  var TRES_DECIMALES = /\.[0-9]{3}/;
  var COMA_TRAS_PUNTO = /\..*,/;

  function esCantidad(tipo) {
    return Object.prototype.hasOwnProperty.call(CARACTERES, tipo);
  }

  function permitido(tipo, texto) {
    return CARACTERES[tipo].test(texto);
  }

  function sinAdorno(tipo, texto) {
    var limpio = texto.replace(/\s/g, "").replace(MONEDA_INICIAL, "").replace(MONEDA_FINAL, "");
    if (tipo === "porcentaje") {
      limpio = limpio.replace(/%/g, "");
    }
    limpio = limpio.replace(COMAS_RARAS, ",");
    return tipo === "entero" && MILES.test(limpio) ? limpio.split(",").join("") : limpio;
  }

  function entendido(texto) {
    if (MILES_CON_DECIMALES.test(texto)) {
      return parseFloat(texto.split(",").join(""));
    }
    if (COMA_DECIMAL.test(texto)) {
      return parseFloat(texto.split(",").join("."));
    }
    return SOLO_PUNTO.test(texto) ? parseFloat(texto) : NaN;
  }

  function escribible(tipo, texto) {
    if (!permitido(tipo, texto) || SEGUNDO_PUNTO.test(texto)) {
      return false;
    }
    if (TRES_DECIMALES.test(texto) && !COMA_TRAS_PUNTO.test(texto)) {
      return false;
    }
    return tipo !== "porcentaje" || !(entendido(texto) > 100);
  }

  function aplicarCantidad(campo, tipo) {
    var nuevo = sinAdorno(tipo, campo.value);
    if (permitido(tipo, nuevo) && nuevo.length <= maximo(campo) && nuevo !== campo.value) {
      campo.value = nuevo;
    }
  }

  function textoQueEntra(evento) {
    if (evento.data) {
      return evento.data;
    }
    return evento.dataTransfer ? evento.dataTransfer.getData("text/plain") : "";
  }

  function insercionAjena(evento, campo, tipo) {
    var clase = evento.inputType || "";
    if (!/^insert/.test(clase) || clase === "insertText" || clase === "insertCompositionText" || evento.isComposing) {
      return;
    }
    var texto = textoQueEntra(evento);
    if (!texto) {
      return;
    }
    var limpio = sinAdorno(tipo, texto);
    var cabe = campo.value.length + texto.length <= maximo(campo);
    if (!(permitido(tipo, limpio) && cabe && (limpio === texto || campo.value === ""))) {
      evento.preventDefault();
    }
  }

  function pegarCantidad(campo, tipo, texto) {
    var inicio = campo.selectionStart || 0;
    var fin = campo.selectionEnd || 0;
    var entra = sinAdorno(tipo, texto);
    var propuesto = campo.value.slice(0, inicio) + entra + campo.value.slice(fin);
    if (!permitido(tipo, propuesto) || propuesto.length > maximo(campo)) {
      return;
    }
    campo.setRangeText(entra, inicio, fin, "end");
  }

  var LIMPIEZA = {
    digitos: soloDigitos,
    matricula: function (texto) { return texto.replace(/[^0-9 \-]/g, ""); },
    usuario: function (texto) { return texto.replace(/[^A-Za-z0-9._\-]/g, ""); },
    codigo_activacion: function (texto) {
      return texto.toUpperCase().split("").filter(function (c) { return ALFABETO_CODIGO.indexOf(c) !== -1; }).join("");
    },
    recibo: function (texto) { return texto.toUpperCase().replace(/[^A-Z0-9|\-]/g, ""); },
    folio: function (texto) { return texto.toUpperCase().replace(/[^A-Z0-9\-]/g, ""); },
    color: function (texto) {
      var cifras = texto.toUpperCase().replace(/[^0-9A-F]/g, "").slice(0, 6);
      return cifras || texto.indexOf("#") !== -1 ? "#" + cifras : "";
    },
    hora: function (texto) {
      var limpio = texto.replace(/[^0-9:]/g, "");
      var dos = limpio.indexOf(":");
      if (dos === -1) {
        return limpio.slice(0, 2);
      }
      return limpio.slice(0, Math.min(dos, 2)) + ":" + limpio.slice(dos + 1).replace(/:/g, "").slice(0, 2);
    }
  };

  function quitarSeparadores(tipo, texto) {
    if (tipo === "digitos") {
      return texto.replace(/[\s\-.()+]/g, "");
    }
    return texto;
  }

  function maximo(campo) {
    var valor = parseInt(campo.getAttribute("data-maximo") || campo.getAttribute("maxlength"), 10);
    return isNaN(valor) ? Infinity : valor;
  }

  function aplicar(campo) {
    var limpiar = LIMPIEZA[campo.getAttribute("data-acepta")];
    if (!limpiar) {
      return;
    }
    var original = campo.value;
    var limpio = limpiar(original).slice(0, maximo(campo));
    if (limpio !== original) {
      var posicion = campo.selectionStart;
      var antes = posicion === null ? limpio.length : limpiar(original.slice(0, posicion)).length;
      campo.value = limpio;
      try {
        campo.setSelectionRange(antes, antes);
      } catch (error) {
      }
    }
  }

  function alPegar(evento) {
    var campo = evento.target;
    var tipo = campo.getAttribute("data-acepta");
    var datos = evento.clipboardData || window.clipboardData;
    if (!(LIMPIEZA[tipo] || esCantidad(tipo)) || !datos) {
      return;
    }
    evento.preventDefault();
    if (esCantidad(tipo)) {
      pegarCantidad(campo, tipo, datos.getData("text") || "");
      return;
    }
    var texto = LIMPIEZA[tipo](quitarSeparadores(tipo, datos.getData("text") || ""));
    var inicio = campo.selectionStart || 0;
    var fin = campo.selectionEnd || 0;
    var espacio = maximo(campo) - (campo.value.length - (fin - inicio));
    campo.setRangeText(texto.slice(0, Math.max(espacio, 0)), inicio, fin, "end");
    aplicar(campo);
  }

  function antesDeEscribir(evento) {
    var campo = evento.target;
    var tipo = campo.getAttribute("data-acepta");
    var limpiar = LIMPIEZA[tipo];
    if (!(limpiar || esCantidad(tipo)) || evento.inputType !== "insertText" || !evento.data) {
      return;
    }
    var inicio = campo.selectionStart || 0;
    var fin = campo.selectionEnd || 0;
    var propuesto = campo.value.slice(0, inicio) + evento.data + campo.value.slice(fin);
    if (esCantidad(tipo)) {
      if (!escribible(tipo, propuesto) || propuesto.length > maximo(campo)) {
        evento.preventDefault();
      }
      return;
    }
    if (limpiar(propuesto) !== propuesto && limpiar(propuesto).length < propuesto.length) {
      evento.preventDefault();
    }
  }

  function aceptado(evento) {
    var campo = evento.target;
    return campo && campo.matches && campo.matches("input[data-acepta]") && campo.type !== "number";
  }

  function alEscribir(evento) {
    var campo = evento.target;
    var tipo = campo.getAttribute("data-acepta");
    antesDeEscribir(evento);
    if (esCantidad(tipo)) {
      insercionAjena(evento, campo, tipo);
    }
  }

  function alCambiar(evento) {
    var campo = evento.target;
    var tipo = campo.getAttribute("data-acepta");
    if (esCantidad(tipo)) {
      aplicarCantidad(campo, tipo);
    } else {
      aplicar(campo);
    }
  }

  document.addEventListener("beforeinput", function (evento) { if (aceptado(evento)) { alEscribir(evento); } }, true);
  document.addEventListener("input", function (evento) { if (aceptado(evento)) { alCambiar(evento); } }, true);
  document.addEventListener("dragstart", function (evento) { if (aceptado(evento) && esCantidad(evento.target.getAttribute("data-acepta"))) { evento.preventDefault(); } });
  document.addEventListener("paste", function (evento) { if (aceptado(evento)) { alPegar(evento); } });
})();
