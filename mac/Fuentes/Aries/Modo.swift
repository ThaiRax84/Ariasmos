import AppKit
import UniformTypeIdentifiers
import AriesNucleo

struct Modo {
    let raiz: URL

    static var raizPorOmision: URL {
        FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/\(Marca.nombre)")
    }

    var archivoCandado: URL {
        raiz.appendingPathComponent("aries.lock")
    }

    private var archivoModo: URL {
        raiz.appendingPathComponent("modo")
    }

    private var archivoConexion: URL {
        raiz.appendingPathComponent("conexion.json")
    }

    func prepararCarpeta() throws {
        try FileManager.default.createDirectory(at: raiz, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: raiz.path)
    }

    func leerUso() -> ModoUso? {
        guard let texto = try? String(contentsOf: archivoModo, encoding: .utf8) else {
            return nil
        }
        return ModoUso(rawValue: texto.trimmingCharacters(in: .whitespacesAndNewlines))
    }

    func guardarUso(_ uso: ModoUso) throws {
        try escribir(Data((uso.rawValue + "\n").utf8), en: archivoModo)
    }

    func olvidarUso() throws {
        if FileManager.default.fileExists(atPath: archivoModo.path) {
            try FileManager.default.removeItem(at: archivoModo)
        }
    }

    func leerConexion() throws -> Conexion {
        try Conexion.leer(archivoConexion.path)
    }

    func guardarConexion(_ conexion: Conexion) throws {
        try escribir(Data(conexion.aJson().utf8), en: archivoConexion)
    }

    @MainActor
    static func pedirConexion() async -> Conexion? {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [UTType.json]
        panel.allowsMultipleSelection = false
        panel.canChooseDirectories = false
        panel.message = "Elige el archivo de conexión que se genera en la computadora principal, en Equipos, «Conectar otra computadora»"
        guard panel.runModal() == .OK, let ruta = panel.url?.path else {
            return nil
        }
        do {
            return try Conexion.leer(ruta)
        } catch {
            let motivo = (error as? ErrorFormato)?.mensaje ?? error.localizedDescription
            NSAlert.hacer(titulo: "No se pudo usar ese archivo.", texto: motivo, estilo: .warning).runModal()
            return nil
        }
    }

    private func escribir(_ datos: Data, en destino: URL) throws {
        try datos.write(to: destino, options: .atomic)
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: destino.path)
    }
}

@MainActor
final class EleccionDeModo: NSObject, NSWindowDelegate {
    private static let ancho: CGFloat = 420

    private let ventana: NSWindow
    private var continuacion: CheckedContinuation<ModoUso?, Never>?

    override init() {
        let pregunta = NSTextField(labelWithString: "¿Cómo vas a usar esta Mac?")
        pregunta.font = .boldSystemFont(ofSize: 17)
        let conectar = NSButton(title: "Conectarme a la computadora principal del negocio", target: nil, action: nil)
        let completo = NSButton(title: "Llevar aquí el programa completo", target: nil, action: nil)
        let pila = NSStackView(views: [pregunta, conectar, completo])
        pila.orientation = .vertical
        pila.alignment = .centerX
        pila.spacing = 14
        pila.edgeInsets = NSEdgeInsets(top: 28, left: 28, bottom: 28, right: 28)
        [conectar, completo].forEach { $0.widthAnchor.constraint(equalToConstant: EleccionDeModo.ancho).isActive = true }
        let marco = NSWindow(contentRect: .zero, styleMask: [.titled, .closable], backing: .buffered, defer: false)
        marco.title = Marca.nombre
        marco.contentView = pila
        marco.setContentSize(pila.fittingSize)
        marco.center()
        marco.isReleasedWhenClosed = false
        ventana = marco
        super.init()
        marco.delegate = self
        conectar.target = self
        conectar.action = #selector(eligioVentana)
        completo.target = self
        completo.action = #selector(eligioCompleto)
    }

    func elegir() async -> ModoUso? {
        await withCheckedContinuation { continuacion in
            self.continuacion = continuacion
            ventana.makeKeyAndOrderFront(nil)
            NSApplication.shared.activarAlFrente()
        }
    }

    func confirmarCompleto() -> Bool {
        let alerta = NSAlert.hacer(
            titulo: "Esta Mac guardará los datos del negocio y solo se usa desde esta Mac.",
            texto: "Si el negocio ya usa una computadora con Windows, elige la otra opción.",
            botones: ["Continuar", "Volver"]
        )
        return alerta.runModal() == .alertFirstButtonReturn
    }

    func cerrar() {
        ventana.delegate = nil
        ventana.close()
    }

    func windowWillClose(_ notificacion: Notification) {
        terminar(con: nil)
    }

    @objc private func eligioVentana() {
        terminar(con: .ventana)
    }

    @objc private func eligioCompleto() {
        terminar(con: .completo)
    }

    private func terminar(con uso: ModoUso?) {
        guard let pendiente = continuacion else {
            return
        }
        continuacion = nil
        pendiente.resume(returning: uso)
    }
}
