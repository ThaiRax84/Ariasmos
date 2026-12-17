import CryptoKit

public enum Huella {
    public static let largo = 32

    public static func sha256(_ der: [UInt8]) throws -> [UInt8] {
        if der.isEmpty {
            throw ErrorFormato("Certificado vacío.")
        }
        return Array(SHA256.hash(data: der))
    }

    public static func coincide(_ der: [UInt8]?, _ esperada: [UInt8]?) -> Bool {
        guard let der, !der.isEmpty, let esperada, esperada.count == largo, let calculada = try? sha256(der) else {
            return false
        }
        return iguales(calculada, esperada)
    }

    public static func iguales(_ a: [UInt8]?, _ b: [UInt8]?) -> Bool {
        guard let a, let b, a.count == b.count else {
            return false
        }
        var diferencia: UInt8 = 0
        for (x, y) in zip(a, b) {
            diferencia |= x ^ y
        }
        return diferencia == 0
    }

    public static func desdeTexto(_ texto: String) throws -> [UInt8] {
        let caracteres = Array(texto.utf8)
        guard caracteres.count == largo * 2 else {
            throw ErrorFormato("La huella debe tener 64 dígitos hexadecimales.")
        }
        return try stride(from: 0, to: caracteres.count, by: 2).map { indice in
            try digito(caracteres[indice]) << 4 | digito(caracteres[indice + 1])
        }
    }

    public static func aTexto(_ huella: [UInt8]) -> String {
        huella.map { byte in
            let hexadecimal = String(byte, radix: 16, uppercase: true)
            return byte < 16 ? "0" + hexadecimal : hexadecimal
        }.joined()
    }

    private static func digito(_ c: UInt8) throws -> UInt8 {
        switch c {
        case 0x30...0x39:
            return c - 0x30
        case 0x41...0x46:
            return c - 0x41 + 10
        default:
            throw ErrorFormato("La huella solo admite dígitos hexadecimales en mayúsculas.")
        }
    }
}
