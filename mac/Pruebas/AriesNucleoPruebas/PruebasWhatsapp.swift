import XCTest
import AriesNucleo

final class PruebasWhatsapp: XCTestCase {
    private let servidor = OrigenPermitido(esquema: "https", host: "servidor", puerto: 443)
    private let origen = "https://servidor/mensajes/"
    private let aplicacion = "whatsapp://send?phone=5215512345678&text=Hola%20mar%C3%ADa"
    private let navegador = "https://web.whatsapp.com/send?phone=5215512345678&text=Hola"
    private let png: [UInt8] = [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0, 0, 0, 0]
    private let jpeg: [UInt8] = [0xFF, 0xD8, 0xFF, 0xE0, 0, 0]

    private func validar(_ json: String, origen: String? = nil, principal: Bool = true, verificado: Bool = true) -> MensajePuente? {
        Puente.validar(json, origen: origen ?? self.origen, permitido: servidor, principal: principal, documentoVerificado: verificado)
    }

    private func abrir(_ url: String) -> String {
        "{\"tipo\":\"abrir_whatsapp\",\"id\":\"a1\",\"url\":\(Json.texto(url))}"
    }

    private func copiar(_ datos: String) -> String {
        "{\"tipo\":\"copiar_imagen\",\"id\":\"a1\",\"datos\":\"\(datos)\"}"
    }

    private func base64(_ bytes: [UInt8]) -> String {
        Data(bytes).base64EncodedString()
    }

    func testAceptaLosEnlacesDeWhatsapp() throws {
        for url in [aplicacion, navegador, "whatsapp://send?phone=12345678&text="] {
            let mensaje = try XCTUnwrap(validar(abrir(url)), url)
            XCTAssertEqual(mensaje.tipo, .abrirWhatsapp)
            XCTAssertEqual(mensaje.direccion, url)
        }
    }

    func testIgnoraCualquierOtroEnlace() {
        let casos = [
            "https://wa.me.evil.com/5215512345678?text=Hola",
            "https://wa.me/5215512345678?text=Hola",
            "https://web.whatsapp.com.evil.com/send?phone=5215512345678&text=Hola",
            "https://user@web.whatsapp.com/send?phone=5215512345678&text=Hola",
            "https://web.whatsapp.com:8443/send?phone=5215512345678&text=Hola",
            "http://web.whatsapp.com/send?phone=5215512345678&text=Hola",
            "whatsapp://call?phone=5215512345678&text=Hola",
            "whatsapp://send?phone=5215512345678&text=Hola&extra=1",
            "whatsapp://send?phone=5215512345678&text=Hola mundo",
            "whatsapp://send?phone=5215512345678&text=Hola\n",
            "whatsapp://send?phone=+5215512345678&text=Hola",
            "whatsapp://send?phone=1234567&text=Hola",
            "whatsapp://send?phone=1234567890123456&text=Hola",
            "whatsapp://send?text=Hola&phone=5215512345678",
            "javascript:alert(1)",
            "file:///Applications/Calculator.app",
            "",
        ]
        for url in casos {
            XCTAssertNil(validar(abrir(url)), url)
        }
    }

    func testIgnoraUnTextoDemasiadoLargoOCaracteresFueraDelConjunto() {
        let base = "whatsapp://send?phone=5215512345678&text="
        XCTAssertNil(validar(abrir(base + String(repeating: "a", count: 4001))))
        XCTAssertNotNil(validar(abrir(base + String(repeating: "a", count: 4000))))
        XCTAssertNil(validar(abrir(base + "\u{00e1}")))
        XCTAssertNil(validar(abrir(base + "a#b")))
    }

    func testIgnoraEnlacesDeUnDocumentoNoVerificadoOUnOrigenAjeno() {
        XCTAssertNil(validar(abrir(aplicacion), verificado: false))
        XCTAssertNil(validar(abrir(aplicacion), principal: false))
        XCTAssertNil(validar(abrir(aplicacion), origen: "https://otro/mensajes/"))
    }

    func testAceptaUnaImagenPngOJpeg() throws {
        let imagen = try XCTUnwrap(validar(copiar(base64(png))))
        XCTAssertEqual(imagen.tipo, .copiarImagen)
        XCTAssertEqual(imagen.imagen, Data(png))
        XCTAssertNotNil(validar(copiar(base64(jpeg))))
    }

    func testIgnoraLoQueNoEsImagenOExcedeElLimite() {
        XCTAssertNil(validar(copiar(base64([0x25, 0x50, 0x44, 0x46, 0x2D, 0x31]))))
        XCTAssertNil(validar(copiar(base64(Array("<svg></svg>".utf8)))))
        XCTAssertNil(validar(copiar("no es base64!")))
        XCTAssertNil(validar(copiar("")))
        var grande = [UInt8](repeating: 0, count: Whatsapp.limiteImagen + 1)
        grande.replaceSubrange(0..<png.count, with: png)
        XCTAssertNil(validar(copiar(base64(grande))))
        var limite = [UInt8](repeating: 0, count: Whatsapp.limiteImagen)
        limite.replaceSubrange(0..<png.count, with: png)
        XCTAssertNotNil(validar(copiar(base64(limite))))
    }

    func testIgnoraImagenesDeUnDocumentoNoVerificadoOConCamposDeMas() {
        let datos = base64(png)
        XCTAssertNil(validar(copiar(datos), verificado: false))
        XCTAssertNil(validar(copiar(datos), principal: false))
        XCTAssertNil(validar("{\"tipo\":\"copiar_imagen\",\"id\":\"a1\",\"datos\":\"\(datos)\",\"extra\":\"x\"}"))
    }
}
