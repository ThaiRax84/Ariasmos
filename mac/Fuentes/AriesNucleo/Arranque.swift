import Foundation

public enum Codigos {
    public static let bien: Int32 = 0
    public static let conexion: Int32 = 2
    public static let sinServidor: Int32 = 4
    public static let huellaDistinta: Int32 = 5
    public static let sinComprobar: Int32 = 6
    public static let navegacion: Int32 = 7
    public static let tiempo: Int32 = 8
    public static let inesperado: Int32 = 9
    public static let servidorLocal: Int32 = 10
    public static let datosMasNuevos: Int32 = 11
    public static let uso: Int32 = 64
}

public enum EstadoArranque: CaseIterable {
    case cargando
    case lista
    case error
}

public enum AccionArranque {
    case nada
    case esperar
    case mostrar
}

public enum Frente {
    case nada
    case ventana
    case splash
}

public struct PasoArranque: Equatable {
    public let accion: AccionArranque
    public let espera: TimeInterval
}

public enum Arranque {
    public static let minimoSplash: TimeInterval = 1.2
    public static let maximoSplash: TimeInterval = 30

    public static func decidir(estado: EstadoArranque, transcurrido: TimeInterval, verificar: Bool, ventanaVisible: Bool) -> PasoArranque {
        if ventanaVisible || verificar {
            return PasoArranque(accion: .nada, espera: 0)
        }
        let limite = estado == .cargando ? maximoSplash : minimoSplash
        let tiempo = max(0, transcurrido)
        if tiempo >= limite {
            return PasoArranque(accion: .mostrar, espera: 0)
        }
        return PasoArranque(accion: .esperar, espera: limite - tiempo)
    }

    public static func alPedirFrente(ventanaVisible: Bool, splashAbierto: Bool) -> Frente {
        if ventanaVisible {
            return .ventana
        }
        return splashAbierto ? .splash : .nada
    }

    public static func cerrarAlCancelarSplash(ventanaVisible: Bool) -> Bool {
        !ventanaVisible
    }
}

public enum ModoUso: String {
    case ventana
    case completo
}

public struct Argumentos: Equatable {
    public let verificar: Bool
    public let modo: ModoUso?
    public let datos: String?

    public init(verificar: Bool, modo: ModoUso?, datos: String?) {
        self.verificar = verificar
        self.modo = modo
        self.datos = datos
    }

    public static func leer(_ argumentos: [String]) -> Argumentos? {
        var verificar = false
        var modo: ModoUso?
        var datos: String?
        var pendientes = argumentos[...]
        while let argumento = pendientes.popFirst() {
            switch argumento {
            case "--verificar" where !verificar:
                verificar = true
            case "--modo" where modo == nil:
                guard let valor = pendientes.popFirst(), let uso = ModoUso(rawValue: valor) else {
                    return nil
                }
                modo = uso
            case "--datos" where datos == nil:
                guard let valor = pendientes.popFirst(), valor.hasPrefix("/") else {
                    return nil
                }
                datos = valor
            default:
                return nil
            }
        }
        if !verificar && (modo != nil || datos != nil) {
            return nil
        }
        return Argumentos(verificar: verificar, modo: modo, datos: datos)
    }
}
