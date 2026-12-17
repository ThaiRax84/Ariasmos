import AppKit
import WebKit
import AriesNucleo

private final class VistaWeb: WKWebView {
    override func willOpenMenu(_ menu: NSMenu, with event: NSEvent) {
        menu.removeAllItems()
    }
}

private final class Cubierta: NSView {
    private let texto = NSTextField(wrappingLabelWithString: "")
    private let reintentar = NSButton(title: "", target: nil, action: nil)

    init() {
        super.init(frame: .zero)
        wantsLayer = true
        layer?.backgroundColor = Paleta.oscuro.cgColor
        texto.textColor = Paleta.claro
        texto.font = .systemFont(ofSize: 12)
        texto.alignment = .center
        configurarBoton()
        addSubview(texto)
        addSubview(reintentar)
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) no se usa")
    }

    override var isFlipped: Bool {
        true
    }

    func conectarBoton(objetivo: AnyObject, accion: Selector) {
        reintentar.target = objetivo
        reintentar.action = accion
    }

    func mostrar(_ mensaje: String, conReintento: Bool) {
        texto.stringValue = mensaje
        reintentar.isHidden = !conReintento
        isHidden = false
        acomodar()
    }

    func ocultarBotonDeReintento() {
        reintentar.isHidden = true
    }

    override func resizeSubviews(withOldSize tamanoAnterior: NSSize) {
        super.resizeSubviews(withOldSize: tamanoAnterior)
        acomodar()
    }

    private func acomodar() {
        let ancho = min(720, max(200, bounds.width - 80))
        let alto = texto.cell?.cellSize(forBounds: NSRect(x: 0, y: 0, width: ancho, height: .greatestFiniteMagnitude)).height ?? 0
        let arriba = bounds.height / 2 - 120
        texto.frame = NSRect(x: (bounds.width - ancho) / 2, y: arriba + max(0, 120 - alto) / 2, width: ancho, height: min(alto, 120))
        reintentar.frame = NSRect(x: (bounds.width - 180) / 2, y: bounds.height / 2 + 16, width: 180, height: 44)
    }

    private func configurarBoton() {
        let parrafo = NSMutableParagraphStyle()
        parrafo.alignment = .center
        reintentar.isBordered = false
        reintentar.wantsLayer = true
        reintentar.layer?.backgroundColor = Paleta.terracotaOscura.cgColor
        reintentar.layer?.cornerRadius = 4
        reintentar.attributedTitle = NSAttributedString(
            string: "Reintentar",
            attributes: [.foregroundColor: NSColor.white, .font: NSFont.boldSystemFont(ofSize: 11), .paragraphStyle: parrafo]
        )
        reintentar.isHidden = true
    }
}

@MainActor
final class VentanaPrincipal: NSObject {
    private static let dominioDeWebKit = "WebKitErrorDomain"
    private static let cargaInterrumpidaPorPolitica = 102
    private static let segundosDeGraciaTrasDescarga: TimeInterval = 30
    private static let segundosParaVerificar: TimeInterval = 120
    private static let zoomMinimo: CGFloat = 0.5
    private static let zoomMaximo: CGFloat = 3.0
    private static let pasoDeZoom: CGFloat = 1.1

    let principal: Bool
    let ventana: NSWindow
    let vista: WKWebView
    private(set) var origen: OrigenPermitido?
    private(set) var documentoVerificado = false
    var alNavegar: (() -> Void)?
    var alReintentar: (() -> Void)?
    var alTerminar: ((Int32) -> Void)?

    private let conexion: Conexion?
    private let verificar: Bool
    private let registro: (String) -> Void
    private let cubierta = Cubierta()
    private let descargas: Descargas
    private let guion: String?
    private var splash: Splash?
    private var temporizadorDeEspera: Timer?
    private var temporizadorDeVerificacion: Timer?
    private var estadoArranque = EstadoArranque.cargando
    private var inicioDelArranque = ProcessInfo.processInfo.systemUptime
    private var ventanaMostrada = false
    private var primeraCarga = true
    private var limpiando = false
    private var cargaProvisional = false
    private var cerrando = false
    private var origenInmediato: String?
    private var ultimaDescarga: Date?
    private var intento = 0

    init(principal: Bool, conexion: Conexion?, verificar: Bool, registro: @escaping (String) -> Void) {
        self.principal = principal
        self.conexion = conexion
        self.verificar = verificar
        self.registro = registro
        let guionLeido = Bundle.main.url(forResource: "puente", withExtension: "js").flatMap { try? String(contentsOf: $0, encoding: .utf8) }
        let puente = PuenteNativo(registro: registro)
        guion = guionLeido
        vista = VistaWeb(frame: .zero, configuration: VentanaPrincipal.configuracion(principal: principal, guion: guionLeido, puente: puente))
        ventana = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1366, height: 860), styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        descargas = Descargas(ventana: ventana, registro: registro)
        super.init()
        puente.anfitriona = self
        vista.navigationDelegate = self
        vista.uiDelegate = self
        armarVentana()
        cubierta.mostrar("Conectando con el servidor…", conReintento: false)
    }

    func arrancar() {
        let splash = Splash(nombre: Marca.nombre, secundario: Marca.secundario, version: Marca.version)
        splash.alCancelar = { [weak self] in
            self?.alCancelarElSplash()
        }
        splash.mostrar()
        self.splash = splash
        inicioDelArranque = ProcessInfo.processInfo.systemUptime
        if verificar {
            temporizadorDeVerificacion = programar(VentanaPrincipal.segundosParaVerificar, #selector(vencioLaVerificacion))
        }
        avanzar()
    }

    func conectar(origen: OrigenPermitido, secreto: String?) {
        iniciarConexion(origen: origen, secreto: secreto, texto: "Conectando con el servidor…")
    }

    func mostrarAvance(_ texto: String) {
        cubierta.mostrar(texto, conReintento: false)
    }

    func fallar(codigo: Int32, mensaje: String, conReintento: Bool) {
        documentoVerificado = false
        registro("Código \(codigo): \(mensaje)")
        vista.stopLoading()
        if let enBlanco = URL(string: "about:blank") {
            limpiando = true
            vista.load(URLRequest(url: enBlanco))
        }
        if verificar {
            alTerminar?(codigo)
            return
        }
        cubierta.mostrar(mensaje, conReintento: conReintento)
        cambiarArranque(.error)
    }

    func mostrarToken(_ token: String) {
        let campo = NSTextField(string: token)
        campo.isEditable = false
        campo.isSelectable = true
        campo.font = .monospacedSystemFont(ofSize: 15, weight: .medium)
        campo.frame = NSRect(x: 0, y: 0, width: 360, height: 26)
        let alerta = NSAlert.hacer(
            titulo: "Escribe este token en el primer paso del asistente.",
            texto: "No se vuelve a mostrar; si lo pierdes, usa \(Marca.nombre) › Token nuevo del asistente.",
            botones: ["Copiar", "Cerrar"]
        )
        alerta.accessoryView = campo
        Task {
            if await alerta.beginSheetModal(for: ventana) == .alertFirstButtonReturn {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(token, forType: .string)
            }
        }
    }

    func traerAlFrente() {
        switch Arranque.alPedirFrente(ventanaVisible: ventanaMostrada, splashAbierto: splash?.estaAbierto ?? false) {
        case .splash:
            splash?.traerAlFrente()
        case .ventana:
            if ventana.isMiniaturized {
                ventana.deminiaturize(nil)
            }
            ventana.makeKeyAndOrderFront(nil)
            NSApplication.shared.activarAlFrente()
        case .nada:
            break
        }
    }

    func imprimir() {
        guard documentoVerificado else {
            return
        }
        let operacion = vista.printOperation(with: NSPrintInfo.shared)
        operacion.view?.frame = vista.bounds
        operacion.runModal(for: ventana, delegate: nil, didRun: nil, contextInfo: nil)
    }

    func acercar() {
        vista.pageZoom = min(VentanaPrincipal.zoomMaximo, vista.pageZoom * VentanaPrincipal.pasoDeZoom)
    }

    func alejar() {
        vista.pageZoom = max(VentanaPrincipal.zoomMinimo, vista.pageZoom / VentanaPrincipal.pasoDeZoom)
    }

    func tamanoReal() {
        vista.pageZoom = 1.0
    }

    func irAtras() {
        vista.goBack()
    }

    func irAdelante() {
        vista.goForward()
    }

    var puedeIrAtras: Bool {
        vista.canGoBack
    }

    var puedeIrAdelante: Bool {
        vista.canGoForward
    }

    private static func configuracion(principal: Bool, guion: String?, puente: PuenteNativo) -> WKWebViewConfiguration {
        let configuracion = WKWebViewConfiguration()
        configuracion.websiteDataStore = .default()
        configuracion.applicationNameForUserAgent = Agente.sufijo(Marca.version, principal: principal)
        configuracion.preferences.javaScriptCanOpenWindowsAutomatically = false
        configuracion.preferences.isElementFullscreenEnabled = false
        if let guion {
            configuracion.userContentController.addUserScript(WKUserScript(source: guion, injectionTime: .atDocumentStart, forMainFrameOnly: true, in: .page))
        }
        configuracion.userContentController.add(puente, contentWorld: .page, name: PuenteNativo.nombreImpresion)
        if principal {
            configuracion.userContentController.add(puente, contentWorld: .page, name: PuenteNativo.nombrePuente)
        }
        return configuracion
    }

    private func armarVentana() {
        vista.allowsBackForwardNavigationGestures = false
        vista.allowsMagnification = false
        vista.allowsLinkPreview = false
        if #available(macOS 13.3, *) {
            vista.isInspectable = false
        }
        let contenedor = NSView()
        for hija in [vista, cubierta] as [NSView] {
            hija.frame = contenedor.bounds
            hija.autoresizingMask = [.width, .height]
            contenedor.addSubview(hija)
        }
        cubierta.conectarBoton(objetivo: self, accion: #selector(alPulsarReintentar))
        ventana.title = Marca.nombre
        ventana.contentView = contenedor
        ventana.contentMinSize = NSSize(width: 900, height: 600)
        ventana.isReleasedWhenClosed = false
        ventana.delegate = self
        restaurarMarco()
    }

    private func restaurarMarco() {
        let nombre = "\(Marca.nombre).Ventana"
        let restaurado = ventana.setFrameUsingName(nombre)
        _ = ventana.setFrameAutosaveName(nombre)
        guard !restaurado, let area = NSScreen.main?.visibleFrame else {
            return
        }
        let ancho = max(900, min(1366, area.width - 40))
        let alto = max(600, min(860, area.height - 40))
        ventana.setFrame(NSRect(x: area.midX - ancho / 2, y: area.midY - alto / 2, width: ancho, height: alto), display: false)
    }

    private func iniciarConexion(origen: OrigenPermitido, secreto: String?, texto: String) {
        intento += 1
        documentoVerificado = false
        self.origen = origen
        descargas.origen = origen
        cubierta.mostrar(texto, conReintento: false)
        let actual = intento
        Task {
            await abrir(origen, secreto: secreto, intento: actual)
        }
    }

    private func abrir(_ origen: OrigenPermitido, secreto: String?, intento actual: Int) async {
        guard guion != nil else {
            fallar(codigo: Codigos.inesperado, mensaje: "Falta un archivo del programa. Instala \(Marca.nombre) de nuevo.", conReintento: false)
            return
        }
        if let conexion {
            let correcta = await identidadCorrecta(conexion, intento: actual)
            if !correcta {
                return
            }
        }
        if let secreto {
            guard await ponerCookieDeArranque(secreto) else {
                fallar(codigo: Codigos.inesperado, mensaje: "No se pudo preparar la conexión local.", conReintento: true)
                return
            }
        }
        guard actual == intento, !cerrando, let inicio = origen.inicio else {
            return
        }
        vista.load(URLRequest(url: inicio))
    }

    private func identidadCorrecta(_ conexion: Conexion, intento actual: Int) async -> Bool {
        let resultado = await Identidad.comprobar(conexion)
        guard actual == intento, !cerrando else {
            return false
        }
        switch resultado {
        case .correcta:
            return true
        case .sinRespuesta:
            fallar(codigo: Codigos.sinServidor, mensaje: "No se pudo conectar con el servidor (\(conexion.direccion), puerto \(conexion.puerto)). Revisa que la computadora principal esté encendida y en la misma red.", conReintento: true)
        case .distinta:
            fallar(codigo: Codigos.huellaDistinta, mensaje: "El servidor respondió con un certificado distinto al del archivo de conexión y no se conectó. Si el certificado de la computadora principal cambió, genera allá un archivo de conexión nuevo y elígelo aquí en el menú \(Marca.nombre) › Elegir archivo de conexión….", conReintento: true)
        }
        return false
    }

    private func ponerCookieDeArranque(_ secreto: String) async -> Bool {
        let propiedades: [HTTPCookiePropertyKey: Any] = [
            .name: "aries_arranque",
            .value: secreto,
            .domain: "127.0.0.1",
            .path: "/",
            .sameSitePolicy: HTTPCookieStringPolicy.sameSiteStrict.rawValue,
            HTTPCookiePropertyKey("HttpOnly"): "TRUE",
        ]
        guard let cookie = HTTPCookie(properties: propiedades) else {
            return false
        }
        await WKWebsiteDataStore.default().httpCookieStore.setCookie(cookie)
        return true
    }

    private func avanzar() {
        temporizadorDeEspera?.invalidate()
        temporizadorDeEspera = nil
        guard !cerrando else {
            return
        }
        let transcurrido = ProcessInfo.processInfo.systemUptime - inicioDelArranque
        let paso = Arranque.decidir(estado: estadoArranque, transcurrido: transcurrido, verificar: verificar, ventanaVisible: ventanaMostrada)
        switch paso.accion {
        case .esperar:
            temporizadorDeEspera = programar(paso.espera, #selector(vencioLaEspera))
        case .mostrar:
            mostrarVentana()
        case .nada:
            break
        }
    }

    private func mostrarVentana() {
        registro("Se muestra la ventana (\(estadoArranque), \(Int((ProcessInfo.processInfo.systemUptime - inicioDelArranque) * 1000)) ms de splash).")
        ventanaMostrada = true
        ventana.makeKeyAndOrderFront(nil)
        NSApplication.shared.activarAlFrente()
        splash?.desvanecer()
        splash = nil
    }

    private func cambiarArranque(_ estado: EstadoArranque) {
        if estadoArranque == .lista {
            return
        }
        estadoArranque = estado
        avanzar()
    }

    private func alCancelarElSplash() {
        if Arranque.cerrarAlCancelarSplash(ventanaVisible: ventanaMostrada) && !cerrando {
            registro("Se cerró el splash antes de abrir la ventana; el programa termina.")
            splash = nil
            NSApplication.shared.terminate(nil)
        }
    }

    private func programar(_ segundos: TimeInterval, _ accion: Selector) -> Timer {
        let temporizador = Timer(timeInterval: segundos, target: self, selector: accion, userInfo: nil, repeats: false)
        RunLoop.main.add(temporizador, forMode: .common)
        return temporizador
    }

    @objc private func vencioLaEspera() {
        avanzar()
    }

    @objc private func vencioLaVerificacion() {
        if primeraCarga {
            fallar(codigo: Codigos.tiempo, mensaje: "El sistema no terminó de abrir a tiempo.", conReintento: true)
        }
    }

    @objc private func alPulsarReintentar() {
        cubierta.ocultarBotonDeReintento()
        if let alReintentar {
            alReintentar()
        } else if let origen {
            conectar(origen: origen, secreto: nil)
        }
    }

    private func terminoLaCarga(_ vistaWeb: WKWebView) {
        cargaProvisional = false
        guard !cerrando, vistaWeb.url?.absoluteString != "about:blank", let origen else {
            return
        }
        guard Certificado.documentoCorrecto(vistaWeb, origen: origen, conexion: conexion) else {
            fallar(codigo: Codigos.sinComprobar, mensaje: "No se pudo comprobar la identidad del servidor. Por seguridad, la ventana no muestra el sistema.", conReintento: true)
            return
        }
        documentoVerificado = true
        cubierta.isHidden = true
        ventana.makeFirstResponder(vista)
        alNavegar?()
        if primeraCarga {
            primeraCarga = false
            temporizadorDeVerificacion?.invalidate()
            registro("Primera pantalla cargada y huella comprobada.")
            if verificar {
                alTerminar?(Codigos.bien)
                return
            }
            cambiarArranque(.lista)
        }
    }

    private func fallaDeNavegacion(_ vistaWeb: WKWebView, _ error: Error) {
        cargaProvisional = false
        let fallo = error as NSError
        let cancelada = (fallo.domain == NSURLErrorDomain && fallo.code == NSURLErrorCancelled)
            || (fallo.domain == VentanaPrincipal.dominioDeWebKit && fallo.code == VentanaPrincipal.cargaInterrumpidaPorPolitica)
        let descargaReciente = ultimaDescarga.map { Date().timeIntervalSince($0) < VentanaPrincipal.segundosDeGraciaTrasDescarga } ?? false
        if !primeraCarga && (cancelada || descargaReciente) {
            if let origen {
                documentoVerificado = Certificado.documentoCorrecto(vistaWeb, origen: origen, conexion: conexion)
            }
            return
        }
        registro("La navegación falló: \(fallo.domain) \(fallo.code)")
        let consejo = principal ? "Revisa el registro en ~/Library/Logs/\(Marca.nombre)." : "Revisa que la computadora principal esté encendida y en la misma red."
        fallar(codigo: Codigos.navegacion, mensaje: "No se pudo abrir el sistema (\(fallo.code)). \(consejo)", conReintento: true)
    }

    private func marcoAutorizado(_ marco: WKFrameInfo) -> Bool {
        guard let origen else {
            return false
        }
        return marco.isMainFrame && Direcciones.permitida(marco.securityOrigin.texto, origen)
    }

    private func decidir(_ accion: WKNavigationAction) -> WKNavigationActionPolicy {
        guard let origen else {
            return .cancel
        }
        let url = accion.request.url
        let texto = url?.absoluteString
        if accion.targetFrame?.isMainFrame == false {
            if Direcciones.permitida(url, origen) {
                return .allow
            }
            registro("Marco bloqueado hacia \(Registro.recortar(texto))")
            return .cancel
        }
        if limpiando && texto == "about:blank" {
            limpiando = false
            return .allow
        }
        let salida = Direcciones.salidaDeFacturas(origenInmediato: origenInmediato, redirigida: cargaProvisional, destino: texto, origen: origen)
        origenInmediato = texto
        if let salida {
            if !NSWorkspace.shared.open(salida) {
                registro("No se pudo abrir el programa de facturas.")
            }
            return .cancel
        }
        guard Direcciones.permitida(url, origen) else {
            registro(url?.scheme?.hasPrefix("http") == false ? "Protocolo externo bloqueado." : "Navegación bloqueada hacia \(Registro.recortar(texto))")
            return .cancel
        }
        if accion.shouldPerformDownload {
            ultimaDescarga = Date()
            return .download
        }
        documentoVerificado = false
        return .allow
    }

    private func decidir(_ respuesta: WKNavigationResponse) -> WKNavigationResponsePolicy {
        guard let origen, Direcciones.permitida(respuesta.response.url, origen) else {
            return .cancel
        }
        let disposicion = (respuesta.response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition")
        let esAdjunto = disposicion?.trimmingCharacters(in: .whitespaces).lowercased().hasPrefix("attachment") == true
        if esAdjunto || !respuesta.canShowMIMEType {
            ultimaDescarga = Date()
            return .download
        }
        return .allow
    }
}

extension VentanaPrincipal: NSWindowDelegate {
    func windowWillClose(_ notificacion: Notification) {
        cerrando = true
        temporizadorDeEspera?.invalidate()
        temporizadorDeVerificacion?.invalidate()
        splash?.cerrar()
        splash = nil
    }
}

extension VentanaPrincipal: WKNavigationDelegate {
    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        decisionHandler(decidir(navigationAction))
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse, decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        decisionHandler(decidir(navigationResponse))
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = descargas
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = descargas
    }

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        cargaProvisional = true
    }

    func webView(_ webView: WKWebView, didCommit navigation: WKNavigation!) {
        cargaProvisional = false
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        terminoLaCarga(webView)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        fallaDeNavegacion(webView, error)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        fallaDeNavegacion(webView, error)
    }

    func webView(_ webView: WKWebView, didReceive challenge: URLAuthenticationChallenge, completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let (disposicion, credencial) = Certificado.responder(challenge, conexion: conexion, registro: registro)
        completionHandler(disposicion, credencial)
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        registro("Falló el proceso de la página; se vuelve a conectar.")
        documentoVerificado = false
        if let origen {
            iniciarConexion(origen: origen, secreto: nil, texto: "La ventana dejó de responder; se está recuperando…")
        }
    }
}

extension VentanaPrincipal: WKUIDelegate {
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let origen, Direcciones.permitida(navigationAction.request.url, origen) {
            webView.load(navigationAction.request)
        } else {
            registro("Ventana nueva bloqueada hacia \(Registro.recortar(navigationAction.request.url?.absoluteString))")
        }
        return nil
    }

    func webViewDidClose(_ webView: WKWebView) {
        registro("La página pidió cerrar la ventana; se ignora.")
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        guard marcoAutorizado(frame) else {
            completionHandler()
            return
        }
        Task {
            _ = await ventana.presentar(NSAlert.hacer(titulo: message))
            completionHandler()
        }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        guard marcoAutorizado(frame) else {
            completionHandler(false)
            return
        }
        Task {
            completionHandler(await ventana.presentar(NSAlert.hacer(titulo: message, botones: ["Aceptar", "Cancelar"])) == .alertFirstButtonReturn)
        }
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (String?) -> Void) {
        guard marcoAutorizado(frame) else {
            completionHandler(nil)
            return
        }
        let campo = NSTextField(string: defaultText ?? "")
        campo.frame = NSRect(x: 0, y: 0, width: 300, height: 24)
        let alerta = NSAlert.hacer(titulo: prompt, botones: ["Aceptar", "Cancelar"])
        alerta.accessoryView = campo
        Task {
            completionHandler(await ventana.presentar(alerta) == .alertFirstButtonReturn ? campo.stringValue : nil)
        }
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        guard marcoAutorizado(frame) else {
            completionHandler(nil)
            return
        }
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.canChooseFiles = true
        Task {
            completionHandler(await panel.beginSheetModal(for: ventana) == .OK ? panel.urls : nil)
        }
    }

    func webView(_ webView: WKWebView, requestMediaCapturePermissionFor origin: WKSecurityOrigin, initiatedByFrame frame: WKFrameInfo, type: WKMediaCaptureType, decisionHandler: @escaping (WKPermissionDecision) -> Void) {
        decisionHandler(.deny)
    }
}
