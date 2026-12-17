import Foundation

public enum Local {
    private static let prefijoListo = "LISTO "
    private static let prefijoToken = "Token del asistente: "
    private static let puertosPermitidos = 1024...65535
    private static let largoToken = 10...64
    private static let largoSecreto = 64

    public static func lineaListo(_ linea: String) -> Int? {
        guard linea.hasPrefix(prefijoListo) else { return nil }
        let digitos = Array(linea.utf8.dropFirst(prefijoListo.utf8.count))
        guard (1...5).contains(digitos.count), digitos[0] != 0x30, digitos.allSatisfy({ (0x30...0x39).contains($0) }) else { return nil }
        guard let puerto = Int(String(decoding: digitos, as: UTF8.self)), puertosPermitidos.contains(puerto) else { return nil }
        return puerto
    }

    public static func lineaToken(_ linea: String) -> String? {
        guard linea.hasPrefix(prefijoToken) else { return nil }
        let token = String(linea.dropFirst(prefijoToken.count))
        guard largoToken.contains(token.count), !token.contains(where: { $0.isWhitespace }) else { return nil }
        return token
    }

    public static func compararVersiones(_ primera: String, _ segunda: String) -> ComparisonResult? {
        guard Agente.versionValida(primera), Agente.versionValida(segunda) else { return nil }
        let izquierda = numeros(primera)
        let derecha = numeros(segunda)
        for (a, b) in zip(izquierda, derecha) where a != b {
            return a < b ? .orderedAscending : .orderedDescending
        }
        return .orderedSame
    }

    public static func secretoValido(_ texto: String) -> Bool {
        let bytes = Array(texto.utf8)
        return bytes.count == largoSecreto && bytes.allSatisfy { (0x30...0x39).contains($0) || (0x61...0x66).contains($0) }
    }

    private static func numeros(_ version: String) -> [Int] {
        version.split(separator: ".").compactMap { Int($0) }
    }
}
