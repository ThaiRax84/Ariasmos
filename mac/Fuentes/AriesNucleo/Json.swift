import Foundation

public struct ErrorFormato: Error, Equatable {
    public let mensaje: String

    public init(_ mensaje: String) {
        self.mensaje = mensaje
    }
}

public struct JsonNumero: Equatable {
    public let texto: String

    public init(_ texto: String) {
        self.texto = texto
    }

    public var esEntero: Bool {
        !texto.utf8.contains { $0 == 0x2E || $0 == 0x65 || $0 == 0x45 }
    }
}

public enum ValorJson {
    case objeto([String: ValorJson])
    case lista([ValorJson])
    case cadena(String)
    case numero(JsonNumero)
    case booleano(Bool)
    case nulo

    public var comoCadena: String? {
        if case .cadena(let texto) = self {
            return texto
        }
        return nil
    }

    public var comoNumero: JsonNumero? {
        if case .numero(let numero) = self {
            return numero
        }
        return nil
    }
}

public enum Json {
    public static let profundidadMaxima = 16

    public static func analizar(_ texto: String) throws -> ValorJson {
        var lector = Lector(texto)
        lector.espacios()
        let valor = try lector.valor(profundidad: 0)
        lector.espacios()
        if !lector.fin {
            throw ErrorFormato("Hay contenido después del final.")
        }
        return valor
    }

    public static func objetoPlano(_ texto: String) throws -> [String: ValorJson] {
        guard case .objeto(let objeto) = try analizar(texto) else {
            throw ErrorFormato("No es un objeto.")
        }
        for (clave, valor) in objeto {
            switch valor {
            case .cadena, .numero:
                continue
            default:
                throw ErrorFormato("El campo \(clave) no es texto ni número.")
            }
        }
        return objeto
    }

    public static func texto(_ valor: String) -> String {
        var salida = "\""
        for escalar in valor.unicodeScalars {
            switch escalar {
            case "\"":
                salida += "\\\""
            case "\\":
                salida += "\\\\"
            case "\n":
                salida += "\\n"
            case "\r":
                salida += "\\r"
            case "\t":
                salida += "\\t"
            default:
                salida += necesitaEscape(escalar) ? escapeUnicode(escalar.value) : String(escalar)
            }
        }
        return salida + "\""
    }

    private static func necesitaEscape(_ escalar: Unicode.Scalar) -> Bool {
        escalar.value < 0x20 || escalar == "<" || escalar == ">" || escalar == "&" || escalar.value == 0x2028 || escalar.value == 0x2029
    }

    private static func escapeUnicode(_ valor: UInt32) -> String {
        let hexadecimal = String(valor, radix: 16)
        return "\\u" + String(repeating: "0", count: 4 - hexadecimal.count) + hexadecimal
    }
}

private enum Car {
    static let tabulador: UInt16 = 0x09
    static let saltoDeLinea: UInt16 = 0x0A
    static let retorno: UInt16 = 0x0D
    static let espacio: UInt16 = 0x20
    static let comillas: UInt16 = 0x22
    static let coma: UInt16 = 0x2C
    static let menos: UInt16 = 0x2D
    static let punto: UInt16 = 0x2E
    static let mas: UInt16 = 0x2B
    static let cero: UInt16 = 0x30
    static let nueve: UInt16 = 0x39
    static let dosPuntos: UInt16 = 0x3A
    static let corcheteAbre: UInt16 = 0x5B
    static let barraInvertida: UInt16 = 0x5C
    static let corcheteCierra: UInt16 = 0x5D
    static let llaveAbre: UInt16 = 0x7B
    static let llaveCierra: UInt16 = 0x7D
    static let eMinuscula: UInt16 = 0x65
    static let eMayuscula: UInt16 = 0x45
}

private struct Lector {
    private let unidades: [UInt16]
    private var posicion = 0

    init(_ texto: String) {
        unidades = Array(texto.utf16)
    }

    var fin: Bool {
        posicion >= unidades.count
    }

    mutating func espacios() {
        while posicion < unidades.count {
            let c = unidades[posicion]
            guard c == Car.espacio || c == Car.tabulador || c == Car.retorno || c == Car.saltoDeLinea else {
                return
            }
            posicion += 1
        }
    }

    mutating func valor(profundidad: Int) throws -> ValorJson {
        if profundidad > Json.profundidadMaxima {
            throw ErrorFormato("Demasiados niveles.")
        }
        let c = try actual()
        switch c {
        case Car.llaveAbre:
            return .objeto(try objeto(profundidad: profundidad))
        case Car.corcheteAbre:
            return .lista(try lista(profundidad: profundidad))
        case Car.comillas:
            return .cadena(try cadena())
        case 0x74:
            try palabra("true")
            return .booleano(true)
        case 0x66:
            try palabra("false")
            return .booleano(false)
        case 0x6E:
            try palabra("null")
            return .nulo
        default:
            if c == Car.menos || (c >= Car.cero && c <= Car.nueve) {
                return .numero(try numero())
            }
            throw ErrorFormato("Valor no válido en la posición \(posicion).")
        }
    }

    private func actual() throws -> UInt16 {
        guard posicion < unidades.count else {
            throw ErrorFormato("El contenido termina antes de tiempo.")
        }
        return unidades[posicion]
    }

    private mutating func esperar(_ c: UInt16) throws {
        let simbolo = String(decoding: [c], as: UTF16.self)
        if try actual() != c {
            throw ErrorFormato("Se esperaba '\(simbolo)' en la posición \(posicion).")
        }
        posicion += 1
    }

    private mutating func palabra(_ palabra: String) throws {
        let esperada = Array(palabra.utf16)
        guard posicion + esperada.count <= unidades.count, unidades[posicion..<posicion + esperada.count].elementsEqual(esperada) else {
            throw ErrorFormato("Valor no válido en la posición \(posicion).")
        }
        posicion += esperada.count
    }

    private mutating func objeto(profundidad: Int) throws -> [String: ValorJson] {
        try esperar(Car.llaveAbre)
        var resultado: [String: ValorJson] = [:]
        espacios()
        if try actual() == Car.llaveCierra {
            posicion += 1
            return resultado
        }
        while true {
            espacios()
            if try actual() != Car.comillas {
                throw ErrorFormato("Se esperaba el nombre de un campo en la posición \(posicion).")
            }
            let clave = try cadena()
            if resultado[clave] != nil {
                throw ErrorFormato("El campo \(clave) está repetido.")
            }
            espacios()
            try esperar(Car.dosPuntos)
            espacios()
            resultado[clave] = try valor(profundidad: profundidad + 1)
            espacios()
            if try separador(cierre: Car.llaveCierra) {
                return resultado
            }
        }
    }

    private mutating func lista(profundidad: Int) throws -> [ValorJson] {
        try esperar(Car.corcheteAbre)
        var resultado: [ValorJson] = []
        espacios()
        if try actual() == Car.corcheteCierra {
            posicion += 1
            return resultado
        }
        while true {
            espacios()
            resultado.append(try valor(profundidad: profundidad + 1))
            espacios()
            if try separador(cierre: Car.corcheteCierra) {
                return resultado
            }
        }
    }

    private mutating func separador(cierre: UInt16) throws -> Bool {
        let c = try actual()
        posicion += 1
        if c == cierre {
            return true
        }
        if c != Car.coma {
            let esperado = String(decoding: [cierre], as: UTF16.self)
            throw ErrorFormato("Se esperaba ',' o '\(esperado)' en la posición \(posicion - 1).")
        }
        return false
    }

    private mutating func cadena() throws -> String {
        try esperar(Car.comillas)
        var salida: [UInt16] = []
        while true {
            let inicio = posicion
            while posicion < unidades.count, unidades[posicion] != Car.comillas, unidades[posicion] != Car.barraInvertida, unidades[posicion] >= Car.espacio {
                posicion += 1
            }
            salida.append(contentsOf: unidades[inicio..<posicion])
            let c = try actual()
            posicion += 1
            if c == Car.comillas {
                return String(decoding: salida, as: UTF16.self)
            }
            if c < Car.espacio {
                throw ErrorFormato("Carácter de control dentro de un texto.")
            }
            salida.append(try escape())
        }
    }

    private mutating func escape() throws -> UInt16 {
        let letra = try actual()
        posicion += 1
        switch letra {
        case Car.comillas, Car.barraInvertida, 0x2F:
            return letra
        case 0x62:
            return 0x08
        case 0x66:
            return 0x0C
        case 0x6E:
            return Car.saltoDeLinea
        case 0x72:
            return Car.retorno
        case 0x74:
            return Car.tabulador
        case 0x75:
            return try codigoUnicode()
        default:
            throw ErrorFormato("Escape no válido dentro de un texto.")
        }
    }

    private mutating func codigoUnicode() throws -> UInt16 {
        guard posicion + 4 <= unidades.count else {
            throw ErrorFormato("Escape \\u incompleto.")
        }
        var codigo: UInt16 = 0
        for unidad in unidades[posicion..<posicion + 4] {
            guard let digito = Lector.digitoHexadecimal(unidad) else {
                throw ErrorFormato("Escape \\u no válido.")
            }
            codigo = codigo << 4 | digito
        }
        posicion += 4
        return codigo
    }

    private static func digitoHexadecimal(_ c: UInt16) -> UInt16? {
        switch c {
        case Car.cero...Car.nueve:
            return c - Car.cero
        case 0x41...0x46:
            return c - 0x41 + 10
        case 0x61...0x66:
            return c - 0x61 + 10
        default:
            return nil
        }
    }

    private mutating func numero() throws -> JsonNumero {
        let inicio = posicion
        if try actual() == Car.menos {
            posicion += 1
        }
        if try actual() == Car.cero {
            posicion += 1
        } else {
            try digitos()
        }
        if posicion < unidades.count, unidades[posicion] == Car.punto {
            posicion += 1
            try digitos()
        }
        if posicion < unidades.count, unidades[posicion] == Car.eMinuscula || unidades[posicion] == Car.eMayuscula {
            posicion += 1
            if try actual() == Car.mas || actual() == Car.menos {
                posicion += 1
            }
            try digitos()
        }
        return JsonNumero(String(decoding: unidades[inicio..<posicion], as: UTF16.self))
    }

    private mutating func digitos() throws {
        let inicio = posicion
        while posicion < unidades.count, unidades[posicion] >= Car.cero, unidades[posicion] <= Car.nueve {
            posicion += 1
        }
        if posicion == inicio {
            throw ErrorFormato("Número no válido en la posición \(inicio).")
        }
    }
}
