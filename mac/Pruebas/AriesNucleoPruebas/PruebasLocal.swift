import XCTest
@testable import AriesNucleo

final class PruebasLocal: XCTestCase {
    func testAceptaUnAvisoListoValido() {
        XCTAssertEqual(Local.lineaListo("LISTO 8080"), 8080)
        XCTAssertEqual(Local.lineaListo("LISTO 1024"), 1024)
        XCTAssertEqual(Local.lineaListo("LISTO 65535"), 65535)
        XCTAssertEqual(Local.lineaListo("LISTO 54321"), 54321)
    }

    func testRechazaUnAvisoListoInvalido() {
        let invalidos = [
            "", "LISTO", "LISTO ", "listo 8080", "LISTO  8080", " LISTO 8080", "LISTO 8080 ",
            "LISTO 0", "LISTO 80", "LISTO 1023", "LISTO 65536", "LISTO 70000", "LISTO 123456",
            "LISTO 08080", "LISTO +8080", "LISTO -8080", "LISTO 80.80", "LISTO 8080 extra",
            "LISTO 8080\n", "LISTO 8080\r", "LISTO \u{0668}\u{0660}\u{0668}\u{0660}", "LISTO abc", "Servidor LISTO 8080",
        ]
        for linea in invalidos {
            XCTAssertNil(Local.lineaListo(linea), linea)
        }
    }

    func testAceptaElTokenDelAsistente() {
        XCTAssertEqual(Local.lineaToken("Token del asistente: abcdefghij"), "abcdefghij")
        XCTAssertEqual(Local.lineaToken("Token del asistente: Xy_9-zAbC1dEf2GhI3jKl4MnO"), "Xy_9-zAbC1dEf2GhI3jKl4MnO")
        XCTAssertEqual(Local.lineaToken("Token del asistente: " + String(repeating: "a", count: 64))?.count, 64)
    }

    func testRechazaUnTokenInvalido() {
        let invalidos = [
            "", "Token del asistente: ", "Token del asistente: corto", "Token del asistente: abcdefghi",
            "Token del asistente: " + String(repeating: "a", count: 65),
            "Token del asistente: abcde fghij", "Token del asistente: abcdefghij ", "Token del asistente:  abcdefghij",
            "Token del asistente: abcdefghij\n", "Token del asistente: abcdefghij\t",
            "token del asistente: abcdefghij", "Instancia creada en /tmp", "Guárdalo: Token del asistente: abcdefghij",
        ]
        for linea in invalidos {
            XCTAssertNil(Local.lineaToken(linea), linea)
        }
    }

    func testCompararVersiones() {
        XCTAssertEqual(Local.compararVersiones("1.2.0", "1.10.0"), .orderedAscending)
        XCTAssertEqual(Local.compararVersiones("1.10.0", "1.2.0"), .orderedDescending)
        XCTAssertEqual(Local.compararVersiones("1.2.0", "1.2.0"), .orderedSame)
        XCTAssertEqual(Local.compararVersiones("0.9.9", "1.0.0"), .orderedAscending)
        XCTAssertEqual(Local.compararVersiones("2.0.0", "1.99.99"), .orderedDescending)
        XCTAssertEqual(Local.compararVersiones("1.2.3", "1.2.4"), .orderedAscending)
        XCTAssertEqual(Local.compararVersiones("99.0.0", "1.2.0"), .orderedDescending)
    }

    func testCompararVersionesInvalidasDaNil() {
        let invalidas = ["", "1.2", "1.2.3.4", "a.b.c", "1.2.x", "1..3", "-1.2.3", "1.2.123456", " 1.2.3"]
        for version in invalidas {
            XCTAssertNil(Local.compararVersiones(version, "1.2.0"), version)
            XCTAssertNil(Local.compararVersiones("1.2.0", version), version)
        }
    }

    func testSecretoValido() {
        XCTAssertTrue(Local.secretoValido(String(repeating: "ab", count: 32)))
        XCTAssertTrue(Local.secretoValido("0123456789abcdef" + String(repeating: "0", count: 48)))
        XCTAssertFalse(Local.secretoValido(""))
        XCTAssertFalse(Local.secretoValido(String(repeating: "ab", count: 31)))
        XCTAssertFalse(Local.secretoValido(String(repeating: "ab", count: 33)))
        XCTAssertFalse(Local.secretoValido(String(repeating: "AB", count: 32)))
        XCTAssertFalse(Local.secretoValido(String(repeating: "zz", count: 32)))
        XCTAssertFalse(Local.secretoValido(String(repeating: "ab", count: 31) + "a\n"))
    }
}
