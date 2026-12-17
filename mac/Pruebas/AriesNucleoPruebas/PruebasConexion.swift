import XCTest
import AriesNucleo

final class PruebasConexion: XCTestCase {
    private func archivo(direccion: String = "servidor", puerto: String = "443", huella: String = huellaAbc, extra: String = "") -> String {
        "{\"producto\": \"ariasmos\", \"formato\": 1, \"direccion\": \"\(direccion)\", \"puerto\": \(puerto), \"huella\": \"\(huella)\"\(extra)}"
    }

    private func leer(_ texto: String) throws -> Conexion {
        try Conexion.desde(Data(texto.utf8))
    }

    func testLeeUnArchivoCorrecto() throws {
        let conexion = try leer(archivo())
        XCTAssertEqual(conexion.direccion, "servidor")
        XCTAssertEqual(conexion.puerto, 443)
        XCTAssertEqual(conexion.huellaTexto, huellaAbc)
        XCTAssertEqual(conexion.inicio.absoluteString, "https://servidor/")
        XCTAssertEqual(conexion.origen, "https://servidor")
    }

    func testPuertoDistintoQuedaEnElOrigen() throws {
        let conexion = try leer(archivo(direccion: "192.168.1.20", puerto: "8443"))
        XCTAssertEqual(conexion.inicio.absoluteString, "https://192.168.1.20:8443/")
        XCTAssertEqual(conexion.origen, "https://192.168.1.20:8443")
    }

    func testAceptaMarcaDeOrdenDeBytes() throws {
        let datos = Data([0xEF, 0xBB, 0xBF]) + Data(archivo().utf8)
        XCTAssertEqual(try Conexion.desde(datos).direccion, "servidor")
    }

    func testRechazaCamposDeMasORepetidos() {
        for extra in [", \"otro\": \"x\"", ", \"producto\": \"ariasmos\""] {
            afirmarErrorFormato(try leer(archivo(extra: extra)), extra)
        }
    }

    func testRechazaCamposDeMenos() {
        afirmarErrorFormato(try leer("{\"producto\": \"ariasmos\", \"formato\": 1, \"direccion\": \"servidor\", \"puerto\": 443}"))
    }

    func testRechazaFormatosIncorrectos() {
        let casos = [
            "{\"producto\": \"otro\", \"formato\": 1, \"direccion\": \"servidor\", \"puerto\": 443, \"huella\": \"\(huellaAbc)\"}",
            "{\"producto\": \"ariasmos\", \"formato\": 2, \"direccion\": \"servidor\", \"puerto\": 443, \"huella\": \"\(huellaAbc)\"}",
            "{\"producto\": \"ariasmos\", \"formato\": \"1\", \"direccion\": \"servidor\", \"puerto\": 443, \"huella\": \"\(huellaAbc)\"}",
            "{\"producto\": \"ariasmos\", \"formato\": 1, \"direccion\": \"servidor\", \"puerto\": \"443\", \"huella\": \"\(huellaAbc)\"}",
            "{\"producto\": \"ariasmos\", \"formato\": 1, \"direccion\": \"servidor\", \"puerto\": 443.0, \"huella\": \"\(huellaAbc)\"}",
            "{\"producto\": \"ariasmos\", \"formato\": 1, \"direccion\": [\"servidor\"], \"puerto\": 443, \"huella\": \"\(huellaAbc)\"}",
            "{\"producto\": \"ariasmos\", \"formato\": 1, \"direccion\": \"servidor\", \"puerto\": 443, \"huella\": \"\(huellaAbc)\"} x",
            "[]",
            "",
        ]
        for caso in casos {
            afirmarErrorFormato(try leer(caso), caso)
        }
    }

    func testRechazaPuertosInvalidos() {
        for puerto in ["0", "65536", "-443", "0443"] {
            afirmarErrorFormato(try leer(archivo(puerto: puerto)), puerto)
        }
    }

    func testRechazaHuellasInvalidas() {
        let casos = [
            "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
            "BA:78:16:BF",
            "BA7816BF8F01CFEA414140DE5DAE2223B00361A396177A9CB410FF61F20015",
            "ZZ7816BF8F01CFEA414140DE5DAE2223B00361A396177A9CB410FF61F20015AD",
        ]
        for huella in casos {
            afirmarErrorFormato(try leer(archivo(huella: huella)), huella)
        }
    }

    func testRechazaDireccionesInvalidas() {
        let casos = [
            "Servidor", "servidor.", "-servidor", "serv idor", "serv_idor", "256.1.1.1", "1.2.3", "192.168.001.1",
            "evil.com/x", "user@servidor", "[::1]", "",
        ]
        for direccion in casos {
            afirmarErrorFormato(try leer(archivo(direccion: direccion)), direccion)
        }
    }

    func testRechazaArchivosGrandes() {
        let texto = archivo(extra: ", \"relleno\": \"\(String(repeating: "a", count: Conexion.tamanoMaximo))\"")
        afirmarErrorFormato(try leer(texto))
    }

    func testRechazaUtf8Invalido() {
        var bytes = Array(archivo().utf8)
        bytes[30] = 0xFF
        afirmarErrorFormato(try Conexion.desde(Data(bytes)))
    }

    func testLeeDesdeDisco() throws {
        let ruta = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString).path
        try archivo(direccion: "localhost", puerto: "9443").write(toFile: ruta, atomically: true, encoding: .utf8)
        defer { try? FileManager.default.removeItem(atPath: ruta) }
        let conexion = try Conexion.leer(ruta)
        XCTAssertEqual(conexion.direccion, "localhost")
        XCTAssertEqual(conexion.puerto, 9443)
    }

    func testIdaYVuelta() throws {
        let conexion = try leer(archivo(direccion: "caja-1", puerto: "8443"))
        let otra = try leer(conexion.aJson())
        XCTAssertEqual(otra.direccion, conexion.direccion)
        XCTAssertEqual(otra.puerto, conexion.puerto)
        XCTAssertEqual(otra.huellaTexto, conexion.huellaTexto)
    }

    func testRechazaUnArchivoQueNoExiste() {
        afirmarErrorFormato(try Conexion.leer("/ruta/que/no/existe-\(UUID().uuidString)"))
    }
}

final class PruebasHuella: XCTestCase {
    private let abc = Array("abc".utf8)

    func testCalculaSha256() throws {
        XCTAssertEqual(Huella.aTexto(try Huella.sha256(abc)), huellaAbc)
    }

    func testComparaContraLaEsperada() throws {
        let esperada = try Huella.desdeTexto(huellaAbc)
        XCTAssertTrue(Huella.coincide(abc, esperada))
        XCTAssertFalse(Huella.coincide(Array("abd".utf8), esperada))
        XCTAssertFalse(Huella.coincide([], esperada))
        XCTAssertFalse(Huella.coincide(abc, [UInt8](repeating: 0, count: 31)))
        XCTAssertFalse(Huella.coincide(nil, esperada))
    }
}
