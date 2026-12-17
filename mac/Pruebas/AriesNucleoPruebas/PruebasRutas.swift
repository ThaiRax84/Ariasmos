import XCTest
import AriesNucleo

final class PruebasRutas: XCTestCase {
    private let hogar = "/Users/caja"

    func testAceptaCarpetasLocales() {
        let casos = [
            "/Users/caja/Respaldos",
            "/Users/caja/Documents/Ariasmos 2026",
            "/Volumes/USB/Cortes",
            "/Volumes/Disco externo/Banco/Descargas",
            "/Users/caja/Library/Mobile Documents/com~apple~CloudDocs/Cortes",
            "/Users/caja/Library/CloudStorage/Dropbox/Cortes",
        ]
        for ruta in casos {
            XCTAssertTrue(Rutas.esCarpetaLocal(ruta, hogar: hogar), ruta)
        }
    }

    func testRechazaRutasPeligrosas() {
        let casos: [String?] = [
            "Respaldos", "Users/caja/Respaldos", "/Users/caja/a/../Respaldos", "/Users/caja/./Respaldos", "/Users/caja//Respaldos",
            "/Users/caja/Respaldos/", "/Users/caja/Res\u{0}paldos", "/Users/caja/Res\npaldos", "/Users/caja/Res\u{7F}paldos",
            "/System/Library", "/Library/Application Support", "/Applications", "/", "/Users/caja", "/Users/caja/",
            "/Users/caja/Library/Preferences", "/Users/caja/Library", "/Users/caja/Library/Application Support/Aries",
            "/Users/caja/Library/Mobile Documents", "/Users/caja/Library/CloudStorage", "/Users/caja/library/preferences",
            "/Users/otro/Respaldos", "/Volumes/USB", "/Volumes", "/Volumes/", "/Users/cajita/Respaldos", "",
            nil,
            "/Users/caja/" + String(repeating: "a", count: Rutas.largoMaximo),
        ]
        for ruta in casos {
            XCTAssertFalse(Rutas.esCarpetaLocal(ruta, hogar: hogar), ruta ?? "nil")
        }
    }

    func testElHogarConBarraFinalSeTrataIgual() {
        XCTAssertTrue(Rutas.esCarpetaLocal("/Users/caja/Respaldos", hogar: "/Users/caja/"))
        XCTAssertFalse(Rutas.esCarpetaLocal("/Users/caja/Respaldos", hogar: "/"))
        XCTAssertFalse(Rutas.esCarpetaLocal("/Users/caja/Respaldos", hogar: ""))
    }

    func testTocaProtegidaDentroYConteniendo() {
        let protegidas = ["/Applications/Aries.app", "/Users/caja/Library/Application Support/Aries"]
        XCTAssertTrue(Rutas.tocaProtegida("/Applications/Aries.app/Contents", protegidas: protegidas))
        XCTAssertTrue(Rutas.tocaProtegida("/Applications/Aries.app", protegidas: protegidas))
        XCTAssertTrue(Rutas.tocaProtegida("/Applications", protegidas: protegidas))
        XCTAssertTrue(Rutas.tocaProtegida("/Users/caja/Library/Application Support/Aries/instancia", protegidas: protegidas))
        XCTAssertTrue(Rutas.tocaProtegida("/Users/caja", protegidas: protegidas))
        XCTAssertFalse(Rutas.tocaProtegida("/Applications/Aries.app2", protegidas: protegidas))
        XCTAssertFalse(Rutas.tocaProtegida("/Users/caja/Respaldos", protegidas: protegidas))
    }
}
