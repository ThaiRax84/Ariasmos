import Foundation

private func esDigito(_ c: UInt8) -> Bool {
    c >= 0x30 && c <= 0x39
}

private func esLetraMinuscula(_ c: UInt8) -> Bool {
    c >= 0x61 && c <= 0x7A
}

private func esLetra(_ c: UInt8) -> Bool {
    esLetraMinuscula(c) || (c >= 0x41 && c <= 0x5A)
}

public enum Direcciones {
    private static let largoMaximo = 8192
    private static let largoMaximoSalida = 2048
    private static let rutaAbrirFacturas = "/facturas/abrir/"

    public static func normalizar(_ direccion: String?) -> String? {
        guard let direccion, !direccion.isEmpty, direccion.utf8.count <= 253 else {
            return nil
        }
        let minusculas = String(decoding: direccion.utf8.map { $0 >= 0x41 && $0 <= 0x5A ? $0 + 32 : $0 }, as: UTF8.self)
        if esIPv4(minusculas) {
            return minusculas
        }
        let partes = minusculas.split(separator: ".", omittingEmptySubsequences: false).map { Array($0.utf8) }
        var todoNumeros = true
        for parte in partes {
            guard let soloDigitos = clasificar(parte) else {
                return nil
            }
            todoNumeros = todoNumeros && soloDigitos
        }
        let terminaEnDigito = partes.count > 1 && (partes.last?.first.map(esDigito) ?? false)
        return todoNumeros || terminaEnDigito ? nil : minusculas
    }

    public static func esIPv4(_ texto: String) -> Bool {
        let partes = texto.split(separator: ".", omittingEmptySubsequences: false)
        return partes.count == 4 && partes.allSatisfy { parte in
            let bytes = Array(parte.utf8)
            let sinCeroInicial = bytes.count == 1 || bytes.first != 0x30
            return (1...3).contains(bytes.count) && sinCeroInicial && bytes.allSatisfy(esDigito) && (Int(parte) ?? 256) <= 255
        }
    }

    public static func permitida(_ texto: String?, _ origen: OrigenPermitido) -> Bool {
        guard let partes = Partes(texto) else {
            return false
        }
        return partes.esquema == origen.esquema.lowercased()
            && partes.host == origen.host.lowercased()
            && (partes.puerto ?? puertoPorOmision(partes.esquema)) == origen.puerto
    }

    public static func permitida(_ url: URL?, _ origen: OrigenPermitido) -> Bool {
        permitida(url?.absoluteString, origen)
    }

    public static func salidaDeFacturas(origenInmediato: String?, redirigida: Bool, destino: String?, origen: OrigenPermitido) -> URL? {
        guard redirigida, permitida(origenInmediato, origen), let destino, !destino.isEmpty, destino.utf16.count <= largoMaximoSalida,
              Partes(origenInmediato)?.rutaYConsulta == rutaAbrirFacturas,
              let salida = Partes(destino), !permitida(destino, origen),
              salida.esquema == "https", salida.hostEsNombre else {
            return nil
        }
        return URL(string: destino)
    }

    private static func clasificar(_ parte: [UInt8]) -> Bool? {
        guard !parte.isEmpty, parte.count <= 63, parte.first != 0x2D, parte.last != 0x2D else {
            return nil
        }
        for c in parte where !esDigito(c) && !esLetraMinuscula(c) && c != 0x2D {
            return nil
        }
        return parte.allSatisfy(esDigito)
    }

    private static func puertoPorOmision(_ esquema: String) -> Int? {
        switch esquema {
        case "https":
            return 443
        case "http":
            return 80
        default:
            return nil
        }
    }

    private struct Partes {
        let esquema: String
        let host: String
        let puerto: Int?
        let rutaYConsulta: String

        var hostEsNombre: Bool {
            !host.isEmpty && host.utf8.allSatisfy { esDigito($0) || esLetraMinuscula($0) || $0 == 0x2D || $0 == 0x2E }
        }

        init?(_ texto: String?) {
            guard let texto, !texto.isEmpty, texto.utf16.count <= Direcciones.largoMaximo,
                  texto.unicodeScalars.allSatisfy({ $0.value > 0x20 && $0.value != 0x7F && $0 != "\\" }),
                  let separador = texto.range(of: "://"), let esquema = Partes.esquema(texto[..<separador.lowerBound]) else {
                return nil
            }
            let resto = texto[separador.upperBound...]
            let finAutoridad = resto.firstIndex { $0 == "/" || $0 == "?" || $0 == "#" } ?? resto.endIndex
            guard let (host, puerto) = Partes.hostYPuerto(resto[..<finAutoridad]) else {
                return nil
            }
            let ruta = resto[finAutoridad...].prefix(while: { $0 != "#" })
            self.esquema = esquema
            self.host = host
            self.puerto = puerto
            self.rutaYConsulta = ruta.isEmpty || ruta.hasPrefix("?") ? "/" + ruta : String(ruta)
        }

        private static func esquema(_ texto: Substring) -> String? {
            guard let primero = texto.utf8.first, esLetra(primero),
                  texto.utf8.allSatisfy({ esDigito($0) || esLetra($0) || [0x2B, 0x2D, 0x2E].contains($0) }) else {
                return nil
            }
            return texto.lowercased()
        }

        private static func hostYPuerto(_ autoridad: Substring) -> (String, Int?)? {
            if autoridad.contains("@") || autoridad.hasPrefix("[") {
                return nil
            }
            guard let dosPuntos = autoridad.lastIndex(of: ":") else {
                return autoridad.isEmpty ? nil : (autoridad.lowercased(), nil)
            }
            let host = autoridad[..<dosPuntos]
            let puerto = autoridad[autoridad.index(after: dosPuntos)...]
            if host.isEmpty {
                return nil
            }
            if puerto.isEmpty {
                return (host.lowercased(), nil)
            }
            guard puerto.utf8.count <= 5, puerto.utf8.allSatisfy(esDigito), let numero = Int(puerto), (1...65535).contains(numero) else {
                return nil
            }
            return (host.lowercased(), numero)
        }
    }
}
