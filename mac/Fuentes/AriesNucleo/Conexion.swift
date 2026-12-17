import Foundation

public struct Conexion {
    public static let tamanoMaximo = 2048
    public static let producto = "ariasmos"
    public static let formato = 1
    private static let campos = ["producto", "formato", "direccion", "puerto", "huella"]

    public let direccion: String
    public let puerto: Int
    public let huella: [UInt8]
    public let inicio: URL

    private init(direccion: String, puerto: Int, huella: [UInt8]) throws {
        let origen = puerto == 443 ? "https://\(direccion)" : "https://\(direccion):\(puerto)"
        guard let inicio = URL(string: origen + "/") else {
            throw ErrorFormato("La dirección del servidor no es válida.")
        }
        self.direccion = direccion
        self.puerto = puerto
        self.huella = huella
        self.inicio = inicio
    }

    public var huellaTexto: String {
        Huella.aTexto(huella)
    }

    public var origen: String {
        String(inicio.absoluteString.dropLast())
    }

    public static func crear(direccion: String, puerto: Int, huella: [UInt8]) throws -> Conexion {
        guard let limpia = Direcciones.normalizar(direccion) else {
            throw ErrorFormato("La dirección del servidor no es un nombre de equipo ni una IP válidos.")
        }
        guard (1...65535).contains(puerto) else {
            throw ErrorFormato("El puerto no es válido.")
        }
        guard huella.count == Huella.largo else {
            throw ErrorFormato("La huella no es válida.")
        }
        return try Conexion(direccion: limpia, puerto: puerto, huella: huella)
    }

    public static func leer(_ ruta: String) throws -> Conexion {
        let atributos: [FileAttributeKey: Any]
        do {
            atributos = try FileManager.default.attributesOfItem(atPath: ruta)
        } catch {
            throw ErrorFormato("No existe el archivo de conexión.")
        }
        if let tamano = atributos[.size] as? Int, tamano > tamanoMaximo {
            throw ErrorFormato("El archivo de conexión es demasiado grande.")
        }
        guard let datos = FileManager.default.contents(atPath: ruta) else {
            throw ErrorFormato("No se pudo leer el archivo de conexión.")
        }
        return try desde(datos)
    }

    public static func desde(_ datos: Data) throws -> Conexion {
        if datos.isEmpty {
            throw ErrorFormato("El archivo de conexión está vacío.")
        }
        if datos.count > tamanoMaximo {
            throw ErrorFormato("El archivo de conexión es demasiado grande.")
        }
        let objeto = try Json.objetoPlano(try texto(de: datos))
        guard objeto.count == campos.count else {
            throw ErrorFormato("El archivo de conexión debe tener exactamente los campos \(campos.joined(separator: ", ")).")
        }
        for campo in campos where objeto[campo] == nil {
            throw ErrorFormato("Falta el campo \(campo).")
        }
        if try cadena(objeto, "producto") != producto {
            throw ErrorFormato("El archivo no es un archivo de conexión.")
        }
        if try entero(objeto, "formato") != formato {
            throw ErrorFormato("Formato de archivo de conexión no soportado.")
        }
        let direccion = try cadena(objeto, "direccion")
        if Direcciones.normalizar(direccion) != direccion {
            throw ErrorFormato("La dirección del servidor no es válida.")
        }
        let puerto = try entero(objeto, "puerto")
        return try crear(direccion: direccion, puerto: puerto, huella: Huella.desdeTexto(try cadena(objeto, "huella")))
    }

    public func aJson() -> String {
        "{\"producto\": \(Json.texto(Conexion.producto)), \"formato\": \(Conexion.formato), \"direccion\": \(Json.texto(direccion)), \"puerto\": \(puerto), \"huella\": \(Json.texto(huellaTexto))}\n"
    }

    private static func texto(de datos: Data) throws -> String {
        let marca = Data([0xEF, 0xBB, 0xBF])
        let cuerpo = datos.starts(with: marca) ? datos.dropFirst(marca.count) : datos[...]
        guard let texto = String(data: cuerpo, encoding: .utf8) else {
            throw ErrorFormato("El archivo de conexión no es UTF-8.")
        }
        return texto
    }

    private static func cadena(_ objeto: [String: ValorJson], _ campo: String) throws -> String {
        guard let valor = objeto[campo]?.comoCadena else {
            throw ErrorFormato("El campo \(campo) debe ser texto.")
        }
        return valor
    }

    private static func entero(_ objeto: [String: ValorJson], _ campo: String) throws -> Int {
        guard let numero = objeto[campo]?.comoNumero, numero.esEntero, numero.texto.utf8.count <= 6,
              numero.texto.utf8.allSatisfy({ $0 >= 0x30 && $0 <= 0x39 }), let valor = Int(numero.texto) else {
            throw ErrorFormato("El campo \(campo) debe ser un número entero.")
        }
        return valor
    }
}
