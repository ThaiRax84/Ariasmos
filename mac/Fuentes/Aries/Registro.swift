import Foundation

enum Registro {
    private static let tamanoMaximo = 512 * 1024
    private static let largoMaximoRenglon = 500
    private static let cerrojo = NSLock()
    private static let formatoDeFecha: DateFormatter = {
        let formato = DateFormatter()
        formato.locale = Locale(identifier: "en_US_POSIX")
        formato.dateFormat = "yyyy-MM-dd HH:mm:ss"
        return formato
    }()

    static func escribir(_ mensaje: String) {
        cerrojo.lock()
        defer { cerrojo.unlock() }
        let limpio = String(mensaje.replacingOccurrences(of: "\r", with: " ").replacingOccurrences(of: "\n", with: " ").prefix(largoMaximoRenglon))
        let renglon = formatoDeFecha.string(from: Date()) + " " + limpio + "\n"
        do {
            try agregar(renglon)
        } catch {
            // Un fallo al escribir el registro no tiene dónde informarse y no debe detener nada.
        }
    }

    static func recortar(_ texto: String?) -> String {
        guard let texto, !texto.isEmpty else {
            return "(vacío)"
        }
        return String(texto.prefix(200))
    }

    private static func agregar(_ renglon: String) throws {
        let carpeta = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Logs/\(Marca.nombre)")
        let archivo = carpeta.appendingPathComponent("registro.log")
        try FileManager.default.createDirectory(at: carpeta, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        try rotarSiHaceFalta(archivo)
        if !FileManager.default.fileExists(atPath: archivo.path) {
            FileManager.default.createFile(atPath: archivo.path, contents: nil, attributes: [.posixPermissions: 0o600])
        }
        let manejador = try FileHandle(forWritingTo: archivo)
        defer { try? manejador.close() }
        try manejador.seekToEnd()
        try manejador.write(contentsOf: Data(renglon.utf8))
    }

    private static func rotarSiHaceFalta(_ archivo: URL) throws {
        guard let atributos = try? FileManager.default.attributesOfItem(atPath: archivo.path),
              let tamano = atributos[.size] as? Int, tamano > tamanoMaximo else {
            return
        }
        let anterior = archivo.appendingPathExtension("1")
        if FileManager.default.fileExists(atPath: anterior.path) {
            try FileManager.default.removeItem(at: anterior)
        }
        try FileManager.default.moveItem(at: archivo, to: anterior)
    }
}
