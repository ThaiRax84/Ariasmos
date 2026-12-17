import AppKit
import AriesNucleo

@main
enum Programa {
    @MainActor
    static func main() {
        guard let argumentos = Argumentos.leer(Array(CommandLine.arguments.dropFirst())) else {
            exit(Codigos.uso)
        }
        umask(0o077)
        let aplicacion = NSApplication.shared
        let delegado = Aplicacion(argumentos: argumentos)
        aplicacion.delegate = delegado
        aplicacion.setActivationPolicy(.regular)
        aplicacion.run()
    }
}
