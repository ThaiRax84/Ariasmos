import XCTest
import AriesNucleo

final class PruebasPuente: XCTestCase {
    private let servidor = OrigenPermitido(esquema: "https", host: "servidor", puerto: 443)
    private let origen = "https://servidor/configuracion/"
    private let hogar = NSHomeDirectory()

    private func validar(_ json: String?, _ origen: String? = nil, principal: Bool = true, verificado: Bool = true, permitido: OrigenPermitido? = nil) -> MensajePuente? {
        Puente.validar(json, origen: origen ?? self.origen, permitido: permitido ?? servidor, principal: principal, documentoVerificado: verificado)
    }

    func testAceptaElegirCarpeta() throws {
        let mensaje = try XCTUnwrap(validar("{\"tipo\":\"elegir_carpeta\",\"id\":\"a1\"}"))
        XCTAssertEqual(mensaje.tipo, .elegirCarpeta)
        XCTAssertEqual(mensaje.id, "a1")
    }

    func testAceptaDarPermiso() throws {
        let ruta = hogar + "/Respaldos/2026"
        let mensaje = try XCTUnwrap(validar("{\"tipo\":\"dar_permiso\",\"id\":\"b2\",\"ruta\":\(Json.texto(ruta))}"))
        XCTAssertEqual(mensaje.tipo, .darPermiso)
        XCTAssertEqual(mensaje.ruta, ruta)
        XCTAssertNotNil(validar("{\"tipo\":\"dar_permiso\",\"id\":\"b2\",\"ruta\":\"/Volumes/USB/Cortes\"}"))
    }

    func testDescartaLoDemas() {
        let ok = "{\"tipo\":\"elegir_carpeta\",\"id\":\"a1\"}"
        let casos: [(String?, String, Bool, Bool)] = [
            (ok, "https://otro/", true, true),
            (ok, "http://servidor/", true, true),
            (ok, "https://servidor:8443/", true, true),
            (ok, origen, false, true),
            (ok, origen, true, false),
            ("{\"tipo\":\"elegir_carpeta\",\"id\":\"a1\",\"extra\":\"x\"}", origen, true, true),
            ("{\"tipo\":\"ejecutar\",\"id\":\"a1\"}", origen, true, true),
            ("{\"tipo\":\"elegir_carpeta\",\"id\":\"a-1\"}", origen, true, true),
            ("{\"tipo\":\"elegir_carpeta\",\"id\":\"\"}", origen, true, true),
            ("{\"tipo\":\"elegir_carpeta\"}", origen, true, true),
            ("{\"tipo\":\"elegir_carpeta\",\"id\":1}", origen, true, true),
            ("\"elegir_carpeta\"", origen, true, true),
            ("{\"tipo\":\"dar_permiso\",\"id\":\"a1\"}", origen, true, true),
            ("{\"tipo\":\"dar_permiso\",\"id\":\"a1\",\"ruta\":\"/\"}", origen, true, true),
            ("{\"tipo\":\"dar_permiso\",\"id\":\"a1\",\"ruta\":\"/System/Library\"}", origen, true, true),
            ("{\"tipo\":\"dar_permiso\",\"id\":\"a1\",\"ruta\":\"/Volumes/USB\"}", origen, true, true),
            ("{\"tipo\":\"dar_permiso\",\"id\":\"a1\",\"ruta\":\"\(hogar)/a/../../etc\"}", origen, true, true),
            ("{\"tipo\":\"dar_permiso\",\"id\":\"a1\",\"ruta\":\"\(hogar)/Library/Preferences\"}", origen, true, true),
            ("{\"tipo\":\"dar_permiso\",\"id\":\"a1\",\"ruta\":\"\(hogar)/a\",\"ruta2\":\"x\"}", origen, true, true),
            (nil, origen, true, true),
        ]
        for (json, procedencia, principal, verificado) in casos {
            XCTAssertNil(validar(json, procedencia, principal: principal, verificado: verificado), "\(json ?? "nil") \(procedencia) \(principal) \(verificado)")
        }
    }

    func testDescartaMensajesLargos() {
        let json = "{\"tipo\":\"elegir_carpeta\",\"id\":\"a1\"" + String(repeating: " ", count: Puente.largoMaximo) + "}"
        XCTAssertNil(validar(json))
    }

    func testElMensajeDelOrigenLocalConPrincipalFalsoSeDescarta() {
        let local = OrigenPermitido.local(puerto: 51000)
        let json = "{\"tipo\":\"elegir_carpeta\",\"id\":\"a1\"}"
        XCTAssertNotNil(validar(json, "http://127.0.0.1:51000/", principal: true, permitido: local))
        XCTAssertNil(validar(json, "http://127.0.0.1:51000/", principal: false, permitido: local))
        XCTAssertNil(validar(json, "http://127.0.0.1:51001/", principal: true, permitido: local))
        XCTAssertNil(validar(json, "https://127.0.0.1:51000/", principal: true, permitido: local))
    }

    func testLasRespuestasSoloLlevanLaRuta() {
        XCTAssertEqual(Puente.respuestaCarpeta("a1", "/Users/caja"), "{\"id\":\"a1\",\"ruta\":\"/Users/caja\"}")
        XCTAssertEqual(Puente.respuestaCarpeta("a1", nil), "{\"id\":\"a1\",\"ruta\":\"\"}")
        XCTAssertEqual(Puente.respuestaCarpeta("a1", "/a/<x>"), "{\"id\":\"a1\",\"ruta\":\"/a/\\u003cx\\u003e\"}")
        XCTAssertEqual(Puente.respuestaPermiso("a1"), "{\"id\":\"a1\"}")
    }

    func testElRechazoSoloSeContestaAlDocumentoVerificadoConUnIdValido() {
        func rechazar(_ json: String?, origen: String = "https://servidor/mensajes/", principal: Bool = true, verificado: Bool = true) -> String? {
            Puente.idParaRechazar(json, origen: origen, permitido: servidor, principal: principal, documentoVerificado: verificado)
        }
        let enlaceAjeno = "{\"tipo\":\"abrir_whatsapp\",\"id\":\"a1\",\"url\":\"whatsapp://call?phone=5215512345678&text=Hola\"}"
        XCTAssertEqual(rechazar(enlaceAjeno), "a1")
        XCTAssertEqual(rechazar("{\"tipo\":\"copiar_imagen\",\"id\":\"a1\",\"datos\":\"no es base64!\"}"), "a1")
        XCTAssertNil(rechazar(enlaceAjeno, verificado: false))
        XCTAssertNil(rechazar(enlaceAjeno, principal: false))
        XCTAssertNil(rechazar(enlaceAjeno, origen: "https://otro/mensajes/"))
        XCTAssertNil(rechazar("{\"tipo\":\"abrir_whatsapp\",\"id\":\"a-1\"}"))
        XCTAssertNil(rechazar("no es json"))
        XCTAssertNil(rechazar(nil))
    }

    func testLaRespuestaDeRechazoLlevaElIdYElMotivo() {
        XCTAssertEqual(Puente.respuestaRechazo("a1", "No"), "{\"id\":\"a1\",\"ok\":false,\"motivo\":\"No\"}")
    }

    func testLaRespuestaSoloDiceSiSePudo() {
        XCTAssertEqual(Puente.respuestaResultado("a1", true), "{\"id\":\"a1\",\"ok\":true}")
        XCTAssertEqual(Puente.respuestaResultado("a1", false), "{\"id\":\"a1\",\"ok\":false}")
    }
}
