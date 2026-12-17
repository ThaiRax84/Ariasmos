import Foundation

final class Proceso {
    var alRenglon: ((String) -> Void)?
    var alTerminar: ((Int32, [String]) -> Void)?

    private static let renglonesGuardados = 20
    private static let renglonMaximo = 65536
    private static let graciaDeLaSalida: TimeInterval = 2
    private static let sinSigpipe: Void = {
        _ = signal(SIGPIPE, SIG_IGN)
    }()

    private let proceso = Process()
    private let entrada = Pipe()
    private let salida = Pipe()
    private let cola = DispatchQueue(label: "aries.proceso")
    private let registro: URL
    private let ocultar: (String) -> Bool
    private var archivo: FileHandle?
    private var pendiente = Data()
    private var ultimos: [String] = []
    private var codigo: Int32?
    private var salidaAcabada = false
    private var avisado = false
    private var entradaCerrada = false

    init(ejecutable: URL, argumentos: [String], entorno: [String: String], carpeta: URL, registro: URL, ocultar: @escaping (String) -> Bool = { _ in false }) {
        _ = Proceso.sinSigpipe
        self.registro = registro
        self.ocultar = ocultar
        proceso.executableURL = ejecutable
        proceso.arguments = argumentos
        proceso.environment = entorno
        proceso.currentDirectoryURL = carpeta
        proceso.standardInput = entrada
        proceso.standardOutput = salida
        proceso.standardError = salida
    }

    func iniciar(entrada texto: String?) throws {
        archivo = try abrirRegistro()
        salida.fileHandleForReading.readabilityHandler = { [weak self] lector in
            let datos = lector.availableData
            if datos.isEmpty {
                lector.readabilityHandler = nil
            }
            self?.cola.async { self?.recibir(datos) }
        }
        proceso.terminationHandler = { [weak self] terminado in
            self?.cola.async { self?.alTerminarElProceso(terminado) }
        }
        try proceso.run()
        if let texto {
            try entrada.fileHandleForWriting.write(contentsOf: Data(texto.utf8))
        }
    }

    func cerrarEntrada() {
        cola.async {
            guard !self.entradaCerrada else { return }
            self.entradaCerrada = true
            do {
                try self.entrada.fileHandleForWriting.close()
            } catch {
                self.alRenglon?("No se pudo cerrar la entrada del proceso: \(error.localizedDescription)")
            }
        }
    }

    func matar() {
        cola.async {
            if self.codigo == nil {
                kill(self.proceso.processIdentifier, SIGKILL)
            }
        }
    }

    private func abrirRegistro() throws -> FileHandle {
        let descriptor = open(registro.path, O_WRONLY | O_APPEND | O_CREAT, 0o600)
        guard descriptor >= 0 else {
            throw NSError(domain: NSPOSIXErrorDomain, code: Int(errno), userInfo: [NSLocalizedDescriptionKey: String(cString: strerror(errno))])
        }
        return FileHandle(fileDescriptor: descriptor, closeOnDealloc: true)
    }

    private func recibir(_ datos: Data) {
        if datos.isEmpty {
            vaciarPendiente()
            salidaAcabada = true
            avisarSiTermino()
            return
        }
        pendiente.append(datos)
        while let salto = pendiente.firstIndex(of: 0x0A) {
            publicar(renglon(de: pendiente[pendiente.startIndex..<salto]))
            pendiente.removeSubrange(pendiente.startIndex...salto)
        }
        if pendiente.count > Proceso.renglonMaximo {
            vaciarPendiente()
        }
    }

    private func vaciarPendiente() {
        guard !pendiente.isEmpty else { return }
        publicar(renglon(de: pendiente))
        pendiente.removeAll()
    }

    private func renglon(de datos: Data) -> String {
        var texto = String(decoding: datos, as: UTF8.self)
        if texto.hasSuffix("\r") {
            texto.removeLast()
        }
        return texto
    }

    private func publicar(_ renglon: String) {
        if !ocultar(renglon) {
            escribirEnRegistro(renglon)
            ultimos.append(renglon)
            if ultimos.count > Proceso.renglonesGuardados {
                ultimos.removeFirst()
            }
        }
        alRenglon?(renglon)
    }

    private func escribirEnRegistro(_ renglon: String) {
        guard let archivo else { return }
        do {
            try archivo.write(contentsOf: Data((renglon + "\n").utf8))
        } catch {
            self.archivo = nil
            alRenglon?("No se pudo escribir en \(registro.path): \(error.localizedDescription)")
        }
    }

    private func alTerminarElProceso(_ terminado: Process) {
        let estado = terminado.terminationStatus
        codigo = terminado.terminationReason == .uncaughtSignal ? 128 + estado : estado
        cola.asyncAfter(deadline: .now() + Proceso.graciaDeLaSalida) {
            self.salidaAcabada = true
            self.salida.fileHandleForReading.readabilityHandler = nil
            self.avisarSiTermino()
        }
        avisarSiTermino()
    }

    private func avisarSiTermino() {
        guard let codigo, salidaAcabada, !avisado else { return }
        avisado = true
        archivo = nil
        alTerminar?(codigo, ultimos)
    }
}
