import XCTest
import AriesNucleo

final class PruebasDirecciones: XCTestCase {
    func testSoloLaDireccionConfigurada() throws {
        let origen = OrigenPermitido(conexion: try conexionDePrueba("servidor", 443))
        let casos: [(String?, Bool)] = [
            ("https://servidor/", true),
            ("https://servidor:443/cobros/1/?a=b#x", true),
            ("https://SERVIDOR/inicio/", true),
            ("http://servidor/", false),
            ("https://servidor:8443/", false),
            ("https://otro/", false),
            ("https://servidor.evil.com/", false),
            ("https://evil.com/servidor", false),
            ("https://usuario@servidor/", false),
            ("file:///C:/Windows/", false),
            ("about:blank", false),
            ("data:text/html,hola", false),
            ("javascript:alert(1)", false),
            ("mailto:a@b.c", false),
            ("/relativa", false),
            ("", false),
            (nil, false),
        ]
        for (url, esperado) in casos {
            XCTAssertEqual(Direcciones.permitida(url, origen), esperado, url ?? "nil")
        }
    }

    func testLaVersionConUrlDecideIgualQueLaDeTexto() throws {
        let origen = OrigenPermitido(conexion: try conexionDePrueba("servidor", 443))
        XCTAssertTrue(Direcciones.permitida(URL(string: "https://servidor/inicio/"), origen))
        XCTAssertFalse(Direcciones.permitida(URL(string: "https://otro/"), origen))
        XCTAssertFalse(Direcciones.permitida(nil as URL?, origen))
    }

    func testSoloLaSalidaRedirigidaDeAbrirFacturas() throws {
        let origen = OrigenPermitido(conexion: try conexionDePrueba("servidor", 443))
        let casos: [(String?, Bool, String, Bool)] = [
            ("https://servidor/facturas/abrir/", true, "https://programa.example/inicio", true),
            ("https://servidor/facturas/abrir/", false, "https://programa.example/inicio", false),
            ("https://servidor/facturas/abrir/?siguiente=x", true, "https://programa.example/", false),
            ("https://servidor/facturas/abrir", true, "https://programa.example/", false),
            ("https://servidor/facturas/", true, "https://programa.example/", false),
            ("https://otro/facturas/abrir/", true, "https://programa.example/", false),
            ("https://servidor/facturas/abrir/", true, "http://programa.example/", false),
            ("https://servidor/facturas/abrir/", true, "https://usuario:clave@programa.example/", false),
            ("https://servidor/facturas/abrir/", true, "file:///C:/Windows/", false),
            ("https://servidor/facturas/abrir/", true, "javascript:alert(1)", false),
            ("https://servidor/facturas/abrir/", true, "https://servidor/inicio/", false),
            ("https://servidor/facturas/abrir/", true, "", false),
            ("https://servidor/Facturas/Abrir/", true, "https://programa.example/", false),
            ("https://servidor/FACTURAS/ABRIR/", true, "https://programa.example/", false),
            ("https://programa.example/inicio", true, "https://otro.example/", false),
            ("https://programa.example/", true, "https://servidor/facturas/abrir/", false),
            (nil, true, "https://programa.example/", false),
        ]
        for (inmediato, redirigida, destino, esperado) in casos {
            let salida = Direcciones.salidaDeFacturas(origenInmediato: inmediato, redirigida: redirigida, destino: destino, origen: origen)
            XCTAssertEqual(salida != nil, esperado, "\(inmediato ?? "nil") -> \(destino)")
        }
    }

    func testRespetaElPuertoYLaIp() throws {
        let origen = OrigenPermitido(conexion: try conexionDePrueba("192.168.0.10", 8443))
        XCTAssertTrue(Direcciones.permitida("https://192.168.0.10:8443/", origen))
        XCTAssertFalse(Direcciones.permitida("https://192.168.0.10/", origen))
        XCTAssertFalse(Direcciones.permitida("https://192.168.0.11:8443/", origen))
    }

    func testNormalizaDirecciones() {
        let casos: [(String, String?)] = [
            ("localhost", "localhost"), ("Caja-1", "caja-1"), ("servidor.local", "servidor.local"), ("10.0.0.1", "10.0.0.1"),
            ("1234", nil), ("a..b", nil), ("host.123", nil),
        ]
        for (entrada, esperada) in casos {
            XCTAssertEqual(Direcciones.normalizar(entrada), esperada, entrada)
        }
    }

    func testElOrigenLocalSoloAceptaHttpEnSuPuerto() {
        let origen = OrigenPermitido.local(puerto: 51234)
        XCTAssertEqual(origen.texto, "http://127.0.0.1:51234")
        XCTAssertTrue(Direcciones.permitida("http://127.0.0.1:51234/", origen))
        XCTAssertTrue(Direcciones.permitida("http://127.0.0.1:51234/cobros/?a=b", origen))
        let rechazadas = [
            "https://127.0.0.1:51234/", "http://localhost:51234/", "http://127.0.0.1:51235/", "http://[::1]:51234/",
            "http://127.0.0.1/", "http://127.0.0.2:51234/", "http://usuario@127.0.0.1:51234/",
        ]
        for url in rechazadas {
            XCTAssertFalse(Direcciones.permitida(url, origen), url)
        }
    }

    func testUnaUrlSinPuertoUsaElDeOmision() {
        XCTAssertTrue(Direcciones.permitida("http://127.0.0.1/", OrigenPermitido.local(puerto: 80)))
        XCTAssertTrue(Direcciones.permitida("https://servidor/", OrigenPermitido(esquema: "https", host: "servidor", puerto: 443)))
        XCTAssertFalse(Direcciones.permitida("https://servidor/", OrigenPermitido(esquema: "https", host: "servidor", puerto: 80)))
    }
}
