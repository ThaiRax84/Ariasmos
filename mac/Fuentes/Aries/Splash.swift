import AppKit
import CoreText

enum Paleta {
    static let oscuro = color(0x14100D)
    static let claro = color(0xF6EDE3)
    static let terracota = color(0xC4662E)
    static let terracotaOscura = color(0x9E431C)
    static let nombre = color(0xD9813F)
    static let texto = color(0xD9C7A6)
    static let version = color(0xA8977D)

    private static func color(_ valor: UInt32) -> NSColor {
        NSColor(
            srgbRed: CGFloat((valor >> 16) & 0xFF) / 255,
            green: CGFloat((valor >> 8) & 0xFF) / 255,
            blue: CGFloat(valor & 0xFF) / 255,
            alpha: 1
        )
    }
}

enum Letras {
    private static let archivoMarca = "cinzel-latin-700-normal.ttf"
    private static let archivoTexto = "nunito-latin-400-normal.ttf"
    private static let nombreMarca = registrar(archivoMarca)
    private static let nombreTexto = registrar(archivoTexto)

    static func marca(_ tamano: CGFloat) -> NSFont {
        nombreMarca.flatMap { NSFont(name: $0, size: tamano) } ?? NSFont(name: "Georgia-Bold", size: tamano) ?? .boldSystemFont(ofSize: tamano)
    }

    static func texto(_ tamano: CGFloat) -> NSFont {
        nombreTexto.flatMap { NSFont(name: $0, size: tamano) } ?? .systemFont(ofSize: tamano)
    }

    private static func registrar(_ archivo: String) -> String? {
        guard let url = Bundle.main.resourceURL?.appendingPathComponent("fuentes").appendingPathComponent(archivo) else {
            return nil
        }
        var error: Unmanaged<CFError>?
        if !CTFontManagerRegisterFontsForURL(url as CFURL, .process, &error) {
            Registro.escribir("No se pudo registrar la letra \(archivo): \(String(describing: error?.takeRetainedValue()))")
        }
        let descriptores = CTFontManagerCreateFontDescriptorsFromURL(url as CFURL) as? [CTFontDescriptor]
        return descriptores?.first.flatMap { CTFontDescriptorCopyAttribute($0, kCTFontNameAttribute) as? String }
    }
}

private final class VistaSplash: NSView {
    private static let ancho: CGFloat = 1280
    private static let alto: CGFloat = 800
    private static let meandro: [CGPoint] = [
        CGPoint(x: 0, y: 30), CGPoint(x: 42, y: 30), CGPoint(x: 42, y: 6), CGPoint(x: 12, y: 6), CGPoint(x: 12, y: 20), CGPoint(x: 30, y: 20), CGPoint(x: 30, y: 14),
    ]

    private let nombre: String
    private let secundario: String
    private let version: String
    private let escena: NSImage?

    init(frame: NSRect, nombre: String, secundario: String, version: String) {
        self.nombre = nombre.uppercased()
        self.secundario = secundario
        self.version = version
        escena = Bundle.main.url(forResource: "escena-vasija", withExtension: "jpg").flatMap { NSImage(contentsOf: $0) }
        super.init(frame: frame)
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) no se usa")
    }

    override var isFlipped: Bool {
        true
    }

    override func draw(_ dirtyRect: NSRect) {
        guard let contexto = NSGraphicsContext.current?.cgContext else {
            return
        }
        contexto.setFillColor(Paleta.oscuro.cgColor)
        contexto.fill(bounds)
        let escala = bounds.width / VistaSplash.ancho
        contexto.scaleBy(x: escala, y: escala)
        NSGraphicsContext.current?.imageInterpolation = .high
        greca(contexto, desde: 0, arriba: true)
        greca(contexto, desde: VistaSplash.alto - 72, arriba: false)
        dibujarContenido(contexto)
    }

    private func dibujarContenido(_ contexto: CGContext) {
        let extra: CGFloat = secundario.isEmpty ? 0 : 40 + 8
        let alto = 375 + 8 + 112 + 8 + 4 + 8 + 6 + 23 + 8 + 27 + extra
        var y = 72 + ((VistaSplash.alto - 144) - alto) / 2
        escena?.draw(
            in: NSRect(x: (VistaSplash.ancho - 760) / 2, y: y, width: 760, height: 375),
            from: .zero, operation: .sourceOver, fraction: 1, respectFlipped: true, hints: nil
        )
        y += 375 + 8
        espaciado(nombre, letra: Letras.marca(112), color: Paleta.nombre, y: y - 14, separacion: 12)
        y += 112 + 8
        if !secundario.isEmpty {
            centrado(secundario, letra: Letras.texto(30), color: Paleta.texto, y: y)
            y += 40 + 8
        }
        contexto.setFillColor(Paleta.terracota.cgColor)
        contexto.fill(CGRect(x: (VistaSplash.ancho - 760) / 2, y: y, width: 760, height: 4))
        y += 4 + 8 + 6
        centrado("Iniciando el sistema…", letra: Letras.texto(17), color: Paleta.texto, y: y)
        y += 23 + 8
        centrado("ver. \(version)", letra: Letras.texto(20), color: Paleta.version, y: y)
    }

    private func centrado(_ texto: String, letra: NSFont, color: NSColor, y: CGFloat) {
        let atributos: [NSAttributedString.Key: Any] = [.font: letra, .foregroundColor: color]
        let ancho = (texto as NSString).size(withAttributes: atributos).width
        (texto as NSString).draw(at: NSPoint(x: (VistaSplash.ancho - ancho) / 2, y: y), withAttributes: atributos)
    }

    private func espaciado(_ texto: String, letra: NSFont, color: NSColor, y: CGFloat, separacion: CGFloat) {
        let atributos: [NSAttributedString.Key: Any] = [.font: letra, .foregroundColor: color]
        let letras = texto.map { String($0) as NSString }
        let anchos = letras.map { $0.size(withAttributes: atributos).width }
        let total = anchos.reduce(0) { $0 + $1 + separacion }
        var x = (VistaSplash.ancho - total) / 2 + separacion / 2
        for (caracter, ancho) in zip(letras, anchos) {
            caracter.draw(at: NSPoint(x: x, y: y), withAttributes: atributos)
            x += ancho + separacion
        }
    }

    private func greca(_ contexto: CGContext, desde y0: CGFloat, arriba: Bool) {
        let ancho = VistaSplash.ancho
        let banda: CGFloat = arriba ? 22 : 14
        contexto.setFillColor(Paleta.terracota.cgColor)
        if arriba {
            contexto.fill(CGRect(x: 0, y: y0, width: ancho, height: 14))
            contexto.fill(CGRect(x: 0, y: y0 + 64, width: ancho, height: 6))
        } else {
            contexto.fill(CGRect(x: 0, y: y0 + 2, width: ancho, height: 6))
            contexto.fill(CGRect(x: 0, y: y0 + 58, width: ancho, height: 14))
        }
        contexto.saveGState()
        contexto.clip(to: CGRect(x: 0, y: y0 + banda, width: ancho, height: 36))
        contexto.setStrokeColor(Paleta.terracota.cgColor)
        contexto.setLineWidth(4)
        contexto.setLineJoin(.miter)
        contexto.setLineCap(.butt)
        for fila in stride(from: CGFloat(0), to: 72, by: 36) {
            for x in stride(from: CGFloat(0), to: ancho, by: 48) {
                contexto.addLines(between: VistaSplash.meandro.map { CGPoint(x: x + $0.x, y: y0 + fila + $0.y) })
                contexto.strokePath()
            }
        }
        contexto.restoreGState()
    }
}

private final class VentanaSplash: NSWindow {
    override var canBecomeKey: Bool {
        true
    }
}

@MainActor
final class Splash: NSObject, NSWindowDelegate {
    private static let duracionDelDesvanecido: TimeInterval = 0.2
    private let ventana: NSWindow
    private var pedido = false
    private(set) var estaAbierto = true
    var alCancelar: (() -> Void)?

    init(nombre: String, secundario: String, version: String) {
        let marco = NSRect(x: 0, y: 0, width: 720, height: 450)
        ventana = VentanaSplash(contentRect: marco, styleMask: [.borderless], backing: .buffered, defer: false)
        super.init()
        ventana.contentView = VistaSplash(frame: marco, nombre: nombre, secundario: secundario, version: version)
        ventana.backgroundColor = Paleta.oscuro
        ventana.level = .floating
        ventana.hasShadow = true
        ventana.isReleasedWhenClosed = false
        ventana.delegate = self
        ventana.center()
    }

    func mostrar() {
        ventana.makeKeyAndOrderFront(nil)
        ventana.displayIfNeeded()
    }

    func desvanecer() {
        pedido = true
        NSAnimationContext.runAnimationGroup { contexto in
            contexto.duration = Splash.duracionDelDesvanecido
            ventana.animator().alphaValue = 0
        }
        Timer.scheduledTimer(timeInterval: Splash.duracionDelDesvanecido, target: self, selector: #selector(cerrarPorTiempo), userInfo: nil, repeats: false)
    }

    func cerrar() {
        pedido = true
        ventana.close()
    }

    func traerAlFrente() {
        if ventana.isMiniaturized {
            ventana.deminiaturize(nil)
        }
        ventana.makeKeyAndOrderFront(nil)
    }

    func windowWillClose(_ notificacion: Notification) {
        estaAbierto = false
        if !pedido {
            alCancelar?()
        }
    }

    @objc private func cerrarPorTiempo() {
        ventana.close()
    }
}
