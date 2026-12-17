import AppKit
import AriesNucleo

@MainActor
final class VentanaPrincipal: NSObject {
    var alNavegar: (() -> Void)?
    var alReintentar: (() -> Void)?
    var alTerminar: ((Int32) -> Void)?

    init(principal: Bool, conexion: Conexion?, verificar: Bool, registro: @escaping (String) -> Void) {
        super.init()
    }

    func arrancar() {}

    func conectar(origen: OrigenPermitido, secreto: String?) {}

    func mostrarAvance(_ texto: String) {}

    func fallar(codigo: Int32, mensaje: String, conReintento: Bool) {}

    func mostrarToken(_ token: String) {}
}
