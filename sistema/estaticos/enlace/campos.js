(function () {
  var FILTROS = {
    nombre: function (texto) { return texto.replace(/[^\p{L}\p{N} ._-]/gu, ""); },
    codigo: function (texto) {
      var limpio = texto.toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 12);
      return limpio.replace(/(.{4})(?=.)/g, "$1-");
    }
  };

  document.addEventListener("input", function (evento) {
    var campo = evento.target;
    var filtro = campo.matches && campo.matches("input[data-enlace-acepta]") ? FILTROS[campo.getAttribute("data-enlace-acepta")] : null;
    if (filtro && filtro(campo.value) !== campo.value) {
      campo.value = filtro(campo.value);
    }
  });
})();
