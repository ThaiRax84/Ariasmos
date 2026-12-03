(function () {
  "use strict";

  function filtrarUsos(formulario) {
    var regimen = formulario.querySelector("[data-regimen]");
    var uso = formulario.querySelector("[data-uso]");
    if (!regimen || !uso) { return; }
    Array.prototype.forEach.call(uso.options, function (opcion) {
      var regimenes = opcion.getAttribute("data-regimenes");
      var admitida = !regimenes || !regimen.value || regimenes.split(" ").indexOf(regimen.value) !== -1;
      opcion.hidden = !admitida;
      opcion.disabled = !admitida;
      if (!admitida && opcion.selected) { uso.value = ""; }
    });
  }

  document.addEventListener("change", function (evento) {
    var control = evento.target;
    if (control && control.matches && control.matches("[data-regimen]") && control.form) { filtrarUsos(control.form); }
  });

  document.addEventListener("copiado", function (evento) {
    var boton = evento.target.closest && evento.target.closest("[data-copiado-texto]");
    if (!boton) { return; }
    var texto = boton.querySelector("span") || boton;
    texto.textContent = boton.getAttribute("data-copiado-texto");
    boton.classList.add("copiado");
  });

  function iniciar() {
    document.querySelectorAll("form").forEach(function (formulario) {
      if (formulario.querySelector("[data-regimen]")) { filtrarUsos(formulario); }
    });
  }

  if (document.readyState === "loading") { document.addEventListener("DOMContentLoaded", iniciar); } else { iniciar(); }
})();
