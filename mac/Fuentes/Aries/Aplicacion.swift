import AppKit
import AriesNucleo

enum Marca {
    static let nombre = textoDelPaquete("CFBundleDisplayName") ?? ProcessInfo.processInfo.processName
    static let secundario = textoDelPaquete("AriesNombreSecundario") ?? ""
    static let version: String = {
        guard let leida = textoDelPaquete("CFBundleShortVersionString"), Agente.versionValida(leida) else {
            return "0.0.0"
        }
        return leida
    }()

    private static func textoDelPaquete(_ clave: String) -> String? {
        guard let valor = Bundle.main.object(forInfoDictionaryKey: clave) as? String, !valor.isEmpty else {
            return nil
        }
        return valor
    }
}

extension NSApplication {
    func activarAlFrente() {
        if #available(macOS 14, *) {
            activate()
        } else {
            activate(ignoringOtherApps: true)
        }
    }
}

extension NSRunningApplication {
    func traerAlFrente() {
        if #available(macOS 14, *) {
            _ = activate(from: NSRunningApplication.current, options: [])
        } else {
            _ = activate(options: [.activateIgnoringOtherApps])
        }
    }
}

@MainActor
final class Aplicacion: NSObject, NSApplicationDelegate, NSMenuItemValidation {
    private let argumentos: Argumentos
    private let modo: Modo
    private var ventana: VentanaPrincipal?
    private var modoCompleto: ModoCompleto?
    private var eleccion: EleccionDeModo?
    private var itemConexion: NSMenuItem?
    private var itemToken: NSMenuItem?
    private var descriptorDelCandado: Int32 = -1
    private var actividad: NSObjectProtocol?
    private var deteniendo = false

    init(argumentos: Argumentos) {
        self.argumentos = argumentos
        modo = Modo(raiz: argumentos.datos.map { URL(fileURLWithPath: $0) } ?? Modo.raizPorOmision)
        super.init()
    }

    func applicationDidFinishLaunching(_ notificacion: Notification) {
        Registro.escribir("Inicio de \(Marca.nombre) \(Marca.version)")
        if argumentos.verificar {
            NSSetUncaughtExceptionHandler { _ in exit(Codigos.inesperado) }
        }
        armarMenus()
        Task { await iniciar() }
    }

    func applicationShouldTerminate(_ aplicacion: NSApplication) -> NSApplication.TerminateReply {
        guard modoCompleto != nil else {
            return .terminateNow
        }
        detenerHijos { Task { @MainActor in NSApplication.shared.reply(toApplicationShouldTerminate: true) } }
        return .terminateLater
    }

    func applicationShouldHandleReopen(_ aplicacion: NSApplication, hasVisibleWindows hayVentanas: Bool) -> Bool {
        ventana?.traerAlFrente()
        return false
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ aplicacion: NSApplication) -> Bool {
        true
    }

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        switch item.action {
        case #selector(imprimir(_:)):
            return ventana?.documentoVerificado ?? false
        case #selector(acercar(_:)), #selector(alejar(_:)), #selector(tamanoReal(_:)):
            return ventana != nil
        case #selector(irAtras(_:)):
            return ventana?.puedeIrAtras ?? false
        case #selector(irAdelante(_:)):
            return ventana?.puedeIrAdelante ?? false
        default:
            return true
        }
    }

    func terminar(_ codigo: Int32) {
        Registro.escribir("Salida con código \(codigo)")
        detenerHijos { exit(codigo) }
    }

    private func iniciar() async {
        guard prepararCarpeta(), argumentos.verificar || esLaUnicaInstancia() else {
            return
        }
        guard let uso = await resolverUso() else {
            return
        }
        itemConexion?.isHidden = uso != .ventana
        itemToken?.isHidden = uso != .completo
        switch uso {
        case .ventana:
            iniciarVentana()
        case .completo:
            iniciarCompleto()
        }
        eleccion?.cerrar()
        eleccion = nil
    }

    private func prepararCarpeta() -> Bool {
        do {
            try modo.prepararCarpeta()
            return true
        } catch {
            abortar("No se pudo preparar la carpeta de datos.", error.localizedDescription, codigo: Codigos.inesperado)
            return false
        }
    }

    private func esLaUnicaInstancia() -> Bool {
        let descriptor = open(modo.archivoCandado.path, O_CREAT | O_RDWR | O_CLOEXEC, 0o600)
        guard descriptor >= 0 else {
            abortar("No se pudo abrir el candado de \(Marca.nombre).", String(cString: strerror(errno)), codigo: Codigos.inesperado)
            return false
        }
        if flock(descriptor, LOCK_EX | LOCK_NB) == 0 {
            descriptorDelCandado = descriptor
            return true
        }
        let motivo = errno
        close(descriptor)
        if motivo == EWOULDBLOCK {
            activarCopiaEnMarcha()
            terminar(Codigos.bien)
        } else {
            abortar("No se pudo tomar el candado de \(Marca.nombre).", String(cString: strerror(motivo)), codigo: Codigos.inesperado)
        }
        return false
    }

    private func activarCopiaEnMarcha() {
        guard let identificador = Bundle.main.bundleIdentifier else {
            return
        }
        let propio = ProcessInfo.processInfo.processIdentifier
        NSRunningApplication.runningApplications(withBundleIdentifier: identificador)
            .first { $0.processIdentifier != propio }?
            .traerAlFrente()
    }

    private func resolverUso() async -> ModoUso? {
        if let indicado = argumentos.modo ?? modo.leerUso() {
            return indicado
        }
        if argumentos.verificar {
            Registro.escribir("Con --verificar hace falta --modo o un modo guardado.")
            terminar(Codigos.uso)
            return nil
        }
        let eleccion = EleccionDeModo()
        self.eleccion = eleccion
        while let uso = await eleccion.elegir() {
            if await guardarEleccion(uso, en: eleccion) {
                return uso
            }
        }
        terminar(Codigos.bien)
        return nil
    }

    private func guardarEleccion(_ uso: ModoUso, en eleccion: EleccionDeModo) async -> Bool {
        var conexion: Conexion?
        switch uso {
        case .ventana:
            conexion = await Modo.pedirConexion()
            if conexion == nil {
                return false
            }
        case .completo:
            if !eleccion.confirmarCompleto() {
                return false
            }
        }
        do {
            if let conexion {
                try modo.guardarConexion(conexion)
            }
            try modo.guardarUso(uso)
            return true
        } catch {
            NSAlert.hacer(titulo: "No se pudo guardar la elección.", texto: error.localizedDescription, estilo: .warning).runModal()
            return false
        }
    }

    private func iniciarVentana() {
        let conexion: Conexion
        do {
            conexion = try modo.leerConexion()
        } catch {
            conexionIlegible(error)
            return
        }
        let principal = crearVentana(principal: false, conexion: conexion)
        principal.arrancar()
        principal.conectar(origen: OrigenPermitido(conexion: conexion), secreto: nil)
    }

    private func iniciarCompleto() {
        guard let recursos = Bundle.main.resourceURL else {
            abortar("Falta la carpeta de recursos de \(Marca.nombre).", "Instala \(Marca.nombre) de nuevo.", codigo: Codigos.inesperado)
            return
        }
        let principal = crearVentana(principal: true, conexion: nil)
        let completo = ModoCompleto(datos: modo.raiz, recursos: recursos, nombre: Marca.nombre, registro: Registro.escribir)
        completo.alAvance = { @Sendable texto in
            Task { @MainActor in principal.mostrarAvance(texto) }
        }
        completo.alListo = { @Sendable origen, secreto in
            Task { @MainActor in principal.conectar(origen: origen, secreto: secreto) }
        }
        completo.alFallar = { @Sendable codigo, texto in
            Task { @MainActor in principal.fallar(codigo: codigo, mensaje: texto, conReintento: codigo != Codigos.datosMasNuevos) }
        }
        completo.alToken = { @Sendable token in
            Task { @MainActor in principal.mostrarToken(token) }
        }
        principal.alReintentar = { completo.reintentar() }
        principal.alNavegar = { completo.alNavegar() }
        modoCompleto = completo
        actividad = ProcessInfo.processInfo.beginActivity(options: .userInitiatedAllowingIdleSystemSleep, reason: "Mantener en marcha el sistema local de \(Marca.nombre)")
        principal.arrancar()
        completo.arrancar()
    }

    private func crearVentana(principal: Bool, conexion: Conexion?) -> VentanaPrincipal {
        let nueva = VentanaPrincipal(principal: principal, conexion: conexion, verificar: argumentos.verificar, registro: Registro.escribir)
        nueva.alTerminar = { [weak self] codigo in self?.terminar(codigo) }
        ventana = nueva
        return nueva
    }

    private func conexionIlegible(_ error: Error) {
        let motivo = (error as? ErrorFormato)?.mensaje ?? error.localizedDescription
        Registro.escribir("Archivo de conexión ilegible: \(motivo)")
        if argumentos.verificar {
            terminar(Codigos.conexion)
            return
        }
        let alerta = NSAlert.hacer(
            titulo: "No se pudo leer el archivo de conexión de esta Mac: \(motivo)",
            texto: "Elige de nuevo el archivo que se genera en la computadora principal (Equipos, «Conectar otra computadora») con el menú \(Marca.nombre) › Elegir archivo de conexión…",
            estilo: .warning,
            botones: ["Elegir archivo…", "Salir"]
        )
        guard alerta.runModal() == .alertFirstButtonReturn else {
            terminar(Codigos.conexion)
            return
        }
        Task {
            let guardada = await cambiarConexion()
            if !guardada {
                terminar(Codigos.conexion)
            }
        }
    }

    private func cambiarConexion() async -> Bool {
        guard let conexion = await Modo.pedirConexion() else {
            return false
        }
        do {
            try modo.guardarConexion(conexion)
        } catch {
            NSAlert.hacer(titulo: "No se pudo guardar el archivo de conexión.", texto: error.localizedDescription, estilo: .warning).runModal()
            return false
        }
        NSAlert.hacer(titulo: "Archivo de conexión guardado.", texto: "Se cerrará; ábrelo de nuevo para conectarte.").runModal()
        terminar(Codigos.bien)
        return true
    }

    private func abortar(_ titulo: String, _ motivo: String, codigo: Int32) {
        Registro.escribir("\(titulo) \(motivo)")
        if !argumentos.verificar {
            NSAlert.hacer(titulo: titulo, texto: motivo, estilo: .critical).runModal()
        }
        terminar(codigo)
    }

    private func detenerHijos(_ hecho: @escaping @Sendable () -> Void) {
        guard let modoCompleto else {
            hecho()
            return
        }
        guard !deteniendo else {
            return
        }
        deteniendo = true
        modoCompleto.detener(hecho)
    }

    @objc private func acercaDe(_ remitente: Any?) {
        NSApplication.shared.orderFrontStandardAboutPanel(options: [
            .applicationName: Marca.nombre,
            .applicationVersion: Marca.version,
            .version: "",
            .credits: NSAttributedString(string: Marca.secundario),
        ])
    }

    @objc private func elegirArchivoDeConexion(_ remitente: Any?) {
        Task { _ = await cambiarConexion() }
    }

    @objc private func tokenNuevo(_ remitente: Any?) {
        modoCompleto?.tokenNuevo()
    }

    @objc private func cambiarUso(_ remitente: Any?) {
        let alerta = NSAlert.hacer(
            titulo: "¿Cambiar cómo se usa esta Mac?",
            texto: "No se borra ningún dato. Se cerrará; ábrelo de nuevo para elegir.",
            botones: ["Cambiar", "Cancelar"]
        )
        guard alerta.runModal() == .alertFirstButtonReturn else {
            return
        }
        do {
            try modo.olvidarUso()
        } catch {
            NSAlert.hacer(titulo: "No se pudo cambiar.", texto: error.localizedDescription, estilo: .warning).runModal()
            return
        }
        terminar(Codigos.bien)
    }

    @objc private func imprimir(_ remitente: Any?) {
        ventana?.imprimir()
    }

    @objc private func acercar(_ remitente: Any?) {
        ventana?.acercar()
    }

    @objc private func alejar(_ remitente: Any?) {
        ventana?.alejar()
    }

    @objc private func tamanoReal(_ remitente: Any?) {
        ventana?.tamanoReal()
    }

    @objc private func irAtras(_ remitente: Any?) {
        ventana?.irAtras()
    }

    @objc private func irAdelante(_ remitente: Any?) {
        ventana?.irAdelante()
    }

    private func armarMenus() {
        let conexion = elemento("Elegir archivo de conexión…", #selector(elegirArchivoDeConexion(_:)), objetivo: self)
        let token = elemento("Token nuevo del asistente…", #selector(tokenNuevo(_:)), objetivo: self)
        conexion.isHidden = true
        token.isHidden = true
        itemConexion = conexion
        itemToken = token
        let alterno = elemento("Acercar", #selector(acercar(_:)), "=", objetivo: self)
        alterno.isHidden = true
        alterno.allowsKeyEquivalentWhenHidden = true
        let ventanas = menu("Ventana", [
            elemento("Minimizar", #selector(NSWindow.performMiniaturize(_:)), "m", objetivo: nil),
            elemento("Zoom", #selector(NSWindow.performZoom(_:)), objetivo: nil),
        ])
        let barra = NSMenu()
        [
            menu(Marca.nombre, [
                elemento("Acerca de \(Marca.nombre)", #selector(acercaDe(_:)), objetivo: self),
                .separator(),
                conexion,
                token,
                elemento("Cambiar cómo se usa esta Mac…", #selector(cambiarUso(_:)), objetivo: self),
                .separator(),
                elemento("Ocultar \(Marca.nombre)", #selector(NSApplication.hide(_:)), "h", objetivo: nil),
                elemento("Salir de \(Marca.nombre)", #selector(NSApplication.terminate(_:)), "q", objetivo: nil),
            ]),
            menu("Archivo", [elemento("Imprimir…", #selector(imprimir(_:)), "p", objetivo: self)]),
            menu("Edición", [
                elemento("Deshacer", Selector(("undo:")), "z", objetivo: nil),
                elemento("Rehacer", Selector(("redo:")), "z", [.command, .shift], objetivo: nil),
                .separator(),
                elemento("Cortar", #selector(NSText.cut(_:)), "x", objetivo: nil),
                elemento("Copiar", #selector(NSText.copy(_:)), "c", objetivo: nil),
                elemento("Pegar", #selector(NSText.paste(_:)), "v", objetivo: nil),
                elemento("Seleccionar todo", #selector(NSText.selectAll(_:)), "a", objetivo: nil),
            ]),
            menu("Visualización", [
                elemento("Acercar", #selector(acercar(_:)), "+", objetivo: self),
                alterno,
                elemento("Alejar", #selector(alejar(_:)), "-", objetivo: self),
                elemento("Tamaño real", #selector(tamanoReal(_:)), "0", objetivo: self),
            ]),
            menu("Ir", [
                elemento("Atrás", #selector(irAtras(_:)), "[", objetivo: self),
                elemento("Adelante", #selector(irAdelante(_:)), "]", objetivo: self),
            ]),
            ventanas,
        ].forEach { barra.addItem($0) }
        NSApplication.shared.mainMenu = barra
        NSApplication.shared.windowsMenu = ventanas.submenu
    }

    private func menu(_ titulo: String, _ elementos: [NSMenuItem]) -> NSMenuItem {
        let contenedor = NSMenuItem()
        let submenu = NSMenu(title: titulo)
        elementos.forEach { submenu.addItem($0) }
        contenedor.submenu = submenu
        return contenedor
    }

    private func elemento(_ titulo: String, _ accion: Selector, _ tecla: String = "", _ modificadores: NSEvent.ModifierFlags = [.command], objetivo: AnyObject?) -> NSMenuItem {
        let nuevo = NSMenuItem(title: titulo, action: accion, keyEquivalent: tecla)
        nuevo.keyEquivalentModifierMask = tecla.isEmpty ? [] : modificadores
        nuevo.target = objetivo
        return nuevo
    }
}
