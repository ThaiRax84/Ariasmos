import Foundation

public enum Whatsapp {
    public static let limiteImagen = 4 * 1024 * 1024
    public static let largoMaximoEnlace = 4200
    public static let largoMaximoDatos = (limiteImagen + 2) / 3 * 4

    private static let firmaPng: [UInt8] = [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]
    private static let firmaJpeg: [UInt8] = [0xFF, 0xD8, 0xFF]
    private static let aplicacion = expresion(#"^whatsapp://send\?phone=[0-9]{8,15}&text=[A-Za-z0-9%._~-]{0,4000}\z"#)
    private static let navegador = expresion(#"^https://web\.whatsapp\.com/send\?phone=[0-9]{8,15}&text=[A-Za-z0-9%._~-]{0,4000}\z"#)

    public static func enlaceValido(_ direccion: String?) -> Bool {
        guard let direccion, direccion.utf16.count <= largoMaximoEnlace else {
            return false
        }
        let rango = NSRange(location: 0, length: direccion.utf16.count)
        return aplicacion.firstMatch(in: direccion, range: rango) != nil || navegador.firstMatch(in: direccion, range: rango) != nil
    }

    public static func decodificarImagen(_ datos: String?) -> Data? {
        guard let datos, !datos.isEmpty, datos.utf16.count <= largoMaximoDatos, datos.utf16.count % 4 == 0,
              let bytes = Data(base64Encoded: datos), !bytes.isEmpty, bytes.count <= limiteImagen else {
            return nil
        }
        return bytes.starts(with: firmaPng) || bytes.starts(with: firmaJpeg) ? bytes : nil
    }

    private static func expresion(_ patron: String) -> NSRegularExpression {
        do {
            return try NSRegularExpression(pattern: patron)
        } catch {
            preconditionFailure("Expresión fija no válida: \(error)")
        }
    }
}
