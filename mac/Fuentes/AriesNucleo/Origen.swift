import Foundation

public struct OrigenPermitido: Equatable, Sendable {
    public let esquema: String
    public let host: String
    public let puerto: Int

    public init(esquema: String, host: String, puerto: Int) {
        self.esquema = esquema
        self.host = host
        self.puerto = puerto
    }

    public init(conexion: Conexion) {
        self.init(esquema: "https", host: conexion.direccion, puerto: conexion.puerto)
    }

    public static func local(puerto: Int) -> OrigenPermitido {
        OrigenPermitido(esquema: "http", host: "127.0.0.1", puerto: puerto)
    }

    public var texto: String {
        "\(esquema)://\(host):\(puerto)"
    }

    public var inicio: URL? {
        var partes = URLComponents()
        partes.scheme = esquema
        partes.host = host
        partes.port = puerto
        partes.path = "/"
        return partes.url
    }
}
