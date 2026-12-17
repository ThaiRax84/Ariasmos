import XCTest
import AriesNucleo

final class PruebasAgenteYJson: XCTestCase {
    func testElAgenteLlevaLaVersion() {
        XCTAssertEqual(Agente.sufijo("0.9.0", principal: true), "Ariasmos/0.9.0 principal")
        XCTAssertEqual(Agente.sufijo("0.9.0", principal: false), "Ariasmos/0.9.0 adicional")
        XCTAssertTrue(Agente.versionValida("0.9.0"))
        XCTAssertFalse(Agente.versionValida("0.9"))
        XCTAssertFalse(Agente.versionValida("1.2.x"))
        XCTAssertFalse(Agente.versionValida("123456.0.0"))
        XCTAssertFalse(Agente.versionValida(nil))
    }

    func testEscapaTextos() {
        XCTAssertEqual(Json.texto("a\"b\\c\n\u{01}"), "\"a\\\"b\\\\c\\n\\u0001\"")
    }

    func testRechazaJsonInvalido() {
        let casos = ["{\"a\":1,}", "{\"a\":01}", "{\"a\":\"\\x\"}", "{\"a\":\"\u{01}\"}", "{a:1}", "{\"a\":1}{", "{\"a\":tru}"]
        for texto in casos {
            afirmarErrorFormato(try Json.analizar(texto), texto)
        }
    }

    func testRechazaDemasiadosNiveles() {
        afirmarErrorFormato(try Json.analizar(String(repeating: "[", count: 40) + String(repeating: "]", count: 40)))
    }

    func testLeeEscapesYUnicode() throws {
        let objeto = try Json.objetoPlano("{\"a\":\"\\u00e1\\ud83d\\ude00\\/\"}")
        XCTAssertEqual(objeto["a"]?.comoCadena, "\u{00e1}\u{1F600}/")
    }
}
