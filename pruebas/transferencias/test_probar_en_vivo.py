import pytest

import probar_en_vivo
from muestras import NEGOCIO
from transferencias import cep

CLAVE = "MBAN01002612010012345678"


@pytest.fixture(autouse=True)
def limitador_limpio(monkeypatch):
    monkeypatch.setattr(cep, "_LIMITADORES", {})


def test_consulta_por_argumentos_y_guarda_respuestas(servidor, tmp_path, capsys):
    argv = ["--fecha", "01/12/2026", "--rastreo", CLAVE, "--emisor", "BBVA", "--cuenta", NEGOCIO, "--monto", "3,500.00", "--base", servidor, "--guardar", str(tmp_path)]
    probar_en_vivo.main(argv)
    salida = capsys.readouterr().out
    assert "estado: confirmado" in salida and "referencia: 1234567" in salida
    assert len(list(tmp_path.iterdir())) == 4


def test_consulta_desde_comprobante(servidor, tmp_path, capsys):
    archivo = tmp_path / "comprobante.txt"
    archivo.write_text(f"Clave de rastreo: {CLAVE}\nFecha: 01/12/2026\nImporte: $3,500.00", encoding="utf-8")
    probar_en_vivo.main(["--comprobante", str(archivo), "--emisor", "40012", "--cuenta", NEGOCIO, "--base", servidor])
    salida = capsys.readouterr().out
    assert "faltan: ('banco_emisor',)" in salida and "estado: confirmado" in salida


def test_compara_catalogo(servidor, capsys):
    probar_en_vivo.main(["--catalogo", "--fecha", "2026-12-01", "--cuenta", NEGOCIO, "--base", servidor])
    salida = capsys.readouterr().out
    assert "falta en el archivo local: 90999 NUEVA" in salida and "ya no está en Banxico (o cambió de clave): 40002 BANAMEX" in salida


def test_faltan_datos():
    with pytest.raises(SystemExit):
        probar_en_vivo.main(["--rastreo", CLAVE, "--cuenta", NEGOCIO])
    with pytest.raises(SystemExit):
        probar_en_vivo.main(["--fecha", "2026-12-01", "--rastreo", CLAVE, "--emisor", "Banco Inventado", "--cuenta", NEGOCIO, "--monto", "10"])
