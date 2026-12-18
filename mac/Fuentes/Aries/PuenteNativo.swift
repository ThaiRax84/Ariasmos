import AppKit
import UniformTypeIdentifiers
import WebKit
import AriesNucleo

extension WKSecurityOrigin {
    var texto: String {
        "\(`protocol`)://\(host)" + (port == 0 ? "" : ":\(port)")
    }
}

extension NSAlert {
    @MainActor
    static func hacer(titulo: String, texto: String = "", estilo: NSAlert.Style = .informational, botones: [String] = ["Aceptar"]) -> NSAlert {
        let alerta = NSAlert()
        alerta.alertStyle = estilo
        alerta.messageText = titulo
        alerta.informativeText = texto
        botones.forEach { alerta.addButton(withTitle: $0) }
        return alerta
    }
}

extension NSWindow {
    @MainActor
    @discardableResult
    func presentar(_ alerta: NSAlert) async -> NSApplication.ModalResponse {
        await alerta.beginSheetModal(for: self)
    }
}

@MainActor
final class PuenteNativo: NSObject, WKScriptMessageHandler {
    static let nombrePuente = "ariasmos"
    static let nombreImpresion = "ariasmosImprimir"
    private static let ajustesDeCarpetas = "x-apple.systempreferences:com.apple.preference.security?Privacy_FilesAndFolders"

    weak var anfitriona: VentanaPrincipal?
    private let registro: (String) -> Void

    init(registro: @escaping (String) -> Void) {
        self.registro = registro
        super.init()
    }

    func userContentController(_ controlador: WKUserContentController, didReceive mensaje: WKScriptMessage) {
        switch mensaje.name {
        case PuenteNativo.nombrePuente:
            recibirPuente(mensaje)
        case PuenteNativo.nombreImpresion:
            recibirImpresion(mensaje)
        default:
            break
        }
    }

    private func recibirPuente(_ mensaje: WKScriptMessage) {
        guard let anfitriona, anfitriona.principal, let permitido = anfitriona.origen, anfitriona.documentoVerificado,
              mensaje.frameInfo.isMainFrame, let json = mensaje.body as? String else {
            return
        }
        let procedencia = mensaje.frameInfo.securityOrigin.texto
        guard let validado = Puente.validar(json, origen: procedencia, permitido: permitido, principal: anfitriona.principal, documentoVerificado: anfitriona.documentoVerificado) else {
            registro("Mensaje de la página descartado (origen \(Registro.recortar(procedencia))).")
            if let id = Puente.idParaRechazar(json, origen: procedencia, permitido: permitido, principal: anfitriona.principal, documentoVerificado: anfitriona.documentoVerificado) {
                responder(Puente.respuestaRechazo(id, "El programa no aceptó el mensaje."))
            }
            return
        }
        Task {
            await ejecutar(validado)
        }
    }

    private func recibirImpresion(_ mensaje: WKScriptMessage) {
        guard let anfitriona, let permitido = anfitriona.origen, mensaje.frameInfo.isMainFrame,
              Direcciones.permitida(mensaje.frameInfo.securityOrigin.texto, permitido), (mensaje.body as? String) == "imprimir" else {
            return
        }
        anfitriona.imprimir()
    }

    private func ejecutar(_ mensaje: MensajePuente) async {
        switch mensaje.tipo {
        case .abrirWhatsapp:
            responder(Puente.respuestaResultado(mensaje.id, abrirWhatsapp(mensaje.direccion)))
        case .copiarImagen:
            responder(Puente.respuestaResultado(mensaje.id, copiarImagen(mensaje.imagen)))
        case .elegirCarpeta:
            responder(Puente.respuestaCarpeta(mensaje.id, await elegirCarpeta()))
        case .darPermiso:
            if let ruta = mensaje.ruta {
                await darPermiso(ruta)
            }
            responder(Puente.respuestaPermiso(mensaje.id))
        }
    }

    private func responder(_ respuesta: String) {
        guard let anfitriona, anfitriona.documentoVerificado else {
            return
        }
        let registro = registro
        anfitriona.vista.callAsyncJavaScript("window.__ariasmosEntregar(JSON.parse(texto))", arguments: ["texto": respuesta], in: nil, in: .page) { resultado in
            if case .failure(let error) = resultado {
                registro("No se pudo contestar a la página: \(error.localizedDescription)")
            }
        }
    }

    private func abrirWhatsapp(_ direccion: String?) -> Bool {
        guard let direccion, let url = URL(string: direccion), NSWorkspace.shared.open(url) else {
            registro("No se pudo abrir WhatsApp.")
            return false
        }
        return true
    }

    private func copiarImagen(_ datos: Data?) -> Bool {
        guard let datos, let origenDeImagen = CGImageSourceCreateWithData(datos as CFData, nil),
              let tipo = CGImageSourceGetType(origenDeImagen) as String?, [UTType.png.identifier, UTType.jpeg.identifier].contains(tipo),
              CGImageSourceGetCount(origenDeImagen) > 0, let imagen = NSImage(data: datos) else {
            registro("La imagen para copiar no es PNG ni JPEG.")
            return false
        }
        NSPasteboard.general.clearContents()
        return NSPasteboard.general.writeObjects([imagen])
    }

    private func elegirCarpeta() async -> String? {
        guard let ventana = anfitriona?.ventana else {
            return nil
        }
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        panel.allowsMultipleSelection = false
        panel.title = "Elige la carpeta"
        panel.prompt = "Elegir esta carpeta"
        return await panel.beginSheetModal(for: ventana) == .OK ? panel.url?.path : nil
    }

    private func darPermiso(_ ruta: String) async {
        guard let ventana = anfitriona?.ventana else {
            return
        }
        guard carpetaAdmitida(ruta) else {
            await ventana.presentar(NSAlert.hacer(titulo: "No se dio el permiso sobre esa carpeta.", texto: "Elige una carpeta propia (no del sistema ni del programa) en un disco de esta Mac.", estilo: .warning))
            return
        }
        let pregunta = NSAlert.hacer(titulo: "Dar permiso", texto: "El sistema va a poder escribir en esta carpeta: \(ruta). macOS puede pedirte permiso. ¿Continuar?", estilo: .informational, botones: ["No", "Sí"])
        guard await ventana.presentar(pregunta) == .alertSecondButtonReturn else {
            return
        }
        switch probarEscritura(en: ruta) {
        case .listo:
            await ventana.presentar(NSAlert.hacer(titulo: "Listo: el sistema ya puede escribir en \(ruta).", texto: "Vuelve a guardar la pantalla."))
        case .denegado:
            await avisarPermisoDenegado(ventana, ruta)
        case .fallo:
            await ventana.presentar(NSAlert.hacer(titulo: "No se dio el permiso sobre esa carpeta.", texto: "Elige una carpeta propia (no del sistema ni del programa) en un disco de esta Mac.", estilo: .warning))
        }
    }

    private func avisarPermisoDenegado(_ ventana: NSWindow, _ ruta: String) async {
        let alerta = NSAlert.hacer(titulo: "macOS no dejó que el sistema escriba en esa carpeta.", texto: "Puedes darle permiso en Ajustes del Sistema, en Privacidad y seguridad: \(ruta)", estilo: .warning, botones: ["Abrir Ajustes", "Cerrar"])
        if await ventana.presentar(alerta) == .alertFirstButtonReturn, let ajustes = URL(string: PuenteNativo.ajustesDeCarpetas) {
            _ = NSWorkspace.shared.open(ajustes)
        }
    }

    private func carpetaAdmitida(_ ruta: String) -> Bool {
        guard let real = realpath(ruta, nil) else {
            return false
        }
        defer { free(real) }
        var esCarpeta: ObjCBool = false
        let protegidas = [Bundle.main.bundlePath, Modo.raizPorOmision.path]
        return String(cString: real) == ruta && FileManager.default.fileExists(atPath: ruta, isDirectory: &esCarpeta) && esCarpeta.boolValue
            && !Rutas.tocaProtegida(ruta, protegidas: protegidas)
    }

    private func probarEscritura(en ruta: String) -> ResultadoEscritura {
        let aleatorio = (0..<6).map { _ in String(format: "%02x", UInt8.random(in: 0...255)) }.joined()
        let archivo = "\(ruta)/.prueba-permiso-\(aleatorio)"
        let descriptor = open(archivo, O_WRONLY | O_CREAT | O_EXCL, 0o600)
        guard descriptor >= 0 else {
            let codigo = errno
            registro("Dar permiso: no se pudo escribir (errno \(codigo)).")
            return codigo == EPERM || codigo == EACCES ? .denegado : .fallo
        }
        close(descriptor)
        if unlink(archivo) != 0 {
            registro("Dar permiso: no se pudo borrar el archivo de prueba.")
        }
        return .listo
    }
}

private enum ResultadoEscritura {
    case listo
    case denegado
    case fallo
}
