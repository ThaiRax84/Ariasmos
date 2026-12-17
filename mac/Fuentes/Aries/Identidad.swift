import Foundation
import Network
import Security
import AriesNucleo

enum ResultadoIdentidad {
    case correcta
    case sinRespuesta
    case distinta
}

enum Identidad {
    static let espera: TimeInterval = 8

    static func comprobar(_ conexion: Conexion) async -> ResultadoIdentidad {
        guard let puerto = NWEndpoint.Port(rawValue: UInt16(truncatingIfNeeded: conexion.puerto)) else {
            return .sinRespuesta
        }
        return await withCheckedContinuation { continuacion in
            Comprobacion(conexion, puerto: puerto, continuacion: continuacion).iniciar()
        }
    }
}

private final class Comprobacion: @unchecked Sendable {
    private let conexion: Conexion
    private let puerto: NWEndpoint.Port
    private let cola = DispatchQueue(label: "identidad-del-servidor")
    private var red: NWConnection?
    private var continuacion: CheckedContinuation<ResultadoIdentidad, Never>?
    private var recibido: [UInt8]?
    private var limite: DispatchWorkItem?

    init(_ conexion: Conexion, puerto: NWEndpoint.Port, continuacion: CheckedContinuation<ResultadoIdentidad, Never>) {
        self.conexion = conexion
        self.puerto = puerto
        self.continuacion = continuacion
    }

    func iniciar() {
        let red = NWConnection(host: NWEndpoint.Host(conexion.direccion), port: puerto, using: NWParameters(tls: opcionesTls(), tcp: NWProtocolTCP.Options()))
        let vencimiento = DispatchWorkItem { [self] in
            terminar(resultadoSinApreton())
        }
        red.stateUpdateHandler = { [self] estado in
            alCambiar(estado)
        }
        self.red = red
        limite = vencimiento
        red.start(queue: cola)
        cola.asyncAfter(deadline: .now() + Identidad.espera, execute: vencimiento)
    }

    private func opcionesTls() -> NWProtocolTLS.Options {
        let opciones = NWProtocolTLS.Options()
        if !Direcciones.esIPv4(conexion.direccion) {
            sec_protocol_options_set_tls_server_name(opciones.securityProtocolOptions, conexion.direccion)
        }
        sec_protocol_options_set_verify_block(opciones.securityProtocolOptions, { [self] _, confianza, completar in
            let hoja = Certificado.hoja(de: sec_trust_copy_ref(confianza).takeRetainedValue())
            recibido = hoja
            completar(Huella.coincide(hoja, conexion.huella))
        }, cola)
        return opciones
    }

    private func alCambiar(_ estado: NWConnection.State) {
        switch estado {
        case .ready:
            terminar(.correcta)
        case .failed(let error):
            Registro.escribir("Comprobación previa: \(error)")
            terminar(resultadoSinApreton())
        default:
            break
        }
    }

    private func resultadoSinApreton() -> ResultadoIdentidad {
        guard let recibido else {
            return .sinRespuesta
        }
        return Huella.coincide(recibido, conexion.huella) ? .correcta : .distinta
    }

    private func terminar(_ resultado: ResultadoIdentidad) {
        guard let continuacion else {
            return
        }
        self.continuacion = nil
        limite?.cancel()
        red?.stateUpdateHandler = nil
        red?.cancel()
        continuacion.resume(returning: resultado)
    }
}
