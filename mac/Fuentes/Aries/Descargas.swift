import AppKit
import WebKit
import AriesNucleo

@MainActor
final class Descargas: NSObject, WKDownloadDelegate {
    var origen: OrigenPermitido?
    private weak var ventana: NSWindow?
    private let registro: (String) -> Void

    init(ventana: NSWindow, registro: @escaping (String) -> Void) {
        self.ventana = ventana
        self.registro = registro
        super.init()
    }

    func download(_ descarga: WKDownload, decideDestinationUsing respuesta: URLResponse, suggestedFilename nombreSugerido: String, completionHandler: @escaping (URL?) -> Void) {
        guard let origen, Direcciones.permitida(descarga.originalRequest?.url, origen) else {
            registro("Descarga bloqueada desde \(Registro.recortar(descarga.originalRequest?.url?.absoluteString))")
            completionHandler(nil)
            return
        }
        Task {
            completionHandler(await elegirDestino(nombreSugerido))
        }
    }

    func download(_ descarga: WKDownload, willPerformHTTPRedirection respuesta: HTTPURLResponse, newRequest solicitud: URLRequest, decisionHandler: @escaping (WKDownload.RedirectPolicy) -> Void) {
        let permitida = origen.map { Direcciones.permitida(solicitud.url, $0) } ?? false
        if !permitida {
            registro("Descarga bloqueada por una redirección hacia \(Registro.recortar(solicitud.url?.absoluteString))")
        }
        decisionHandler(permitida ? .allow : .cancel)
    }

    func download(_ descarga: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        registro("La descarga falló: \(error.localizedDescription)")
    }

    private func elegirDestino(_ nombreSugerido: String) async -> URL? {
        guard let ventana else {
            return nil
        }
        let panel = NSSavePanel()
        panel.title = "Guardar como"
        panel.nameFieldStringValue = nombreSeguro(nombreSugerido)
        panel.directoryURL = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first
        panel.canCreateDirectories = true
        guard await panel.beginSheetModal(for: ventana) == .OK, let destino = panel.url else {
            return nil
        }
        return liberar(destino)
    }

    private func liberar(_ destino: URL) -> URL? {
        guard FileManager.default.fileExists(atPath: destino.path) else {
            return destino
        }
        do {
            try FileManager.default.removeItem(at: destino)
            return destino
        } catch {
            registro("No se pudo reemplazar el archivo elegido: \(error.localizedDescription)")
            return nil
        }
    }

    private func nombreSeguro(_ sugerido: String) -> String {
        let ultimo = (sugerido as NSString).lastPathComponent.filter { $0 != "/" && $0 != ":" }
        return ultimo.isEmpty ? "descarga" : ultimo
    }
}
