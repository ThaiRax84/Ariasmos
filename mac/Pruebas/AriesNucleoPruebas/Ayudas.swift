import XCTest
import AriesNucleo

func afirmarErrorFormato<T>(_ expresion: @autoclosure () throws -> T, _ detalle: String = "", archivo: StaticString = #filePath, linea: UInt = #line) {
    XCTAssertThrowsError(try expresion(), detalle, file: archivo, line: linea) { error in
        XCTAssertTrue(error is ErrorFormato, "\(detalle) \(error)", file: archivo, line: linea)
    }
}

func conexionDePrueba(_ direccion: String, _ puerto: Int) throws -> Conexion {
    try Conexion.crear(direccion: direccion, puerto: puerto, huella: Huella.sha256([1]))
}

let huellaAbc = "BA7816BF8F01CFEA414140DE5DAE2223B00361A396177A9CB410FF61F20015AD"
