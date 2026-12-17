import AppKit
import AriesNucleo
import Foundation
import Security

final class ModoCompleto {
    var alAvance: ((String) -> Void)?
    var alListo: ((OrigenPermitido, String) -> Void)?
    var alFallar: ((Int32, String) -> Void)?
    var alToken: ((String) -> Void)?

    private enum Fase {
        case inactivo, arrancando, ejecutando, fallido, deteniendo
    }

    private struct Resultado {
        let codigo: Int32
        let token: String?
    }

    private final class Vigilado {
        var proceso: Proceso?
        var espera: DispatchWorkItem?
        var fallos = 0
        var inicio = Date()
    }

    private static let codigoServidorLocal: Int32 = 10
    private static let esperasDeReinicio: [TimeInterval] = [10, 30, 60]
    private static let horaSinFallos: TimeInterval = 3600
    private static let esperaDelTrabajador: TimeInterval = 60
    private static let limiteDeListo: TimeInterval = 60
    private static let limiteDeParada: TimeInterval = 30
    private static let limiteDeInicializar: TimeInterval = 60
    private static let limiteDeRespaldo: TimeInterval = 600
    private static let limiteDeMigracion: TimeInterval = 900
    private static let tamanoDeRotacion: UInt64 = 5 * 1024 * 1024
    private static let copiasDeRegistro = 8
    private static let registrosDeHijos = ["arranque.log", "servidor.log", "trabajador.log"]
    private static let sinConfigurar = "La instalación todavía no está configurada"

    private let datos: URL
    private let registro: (String) -> Void
    private let instancia: URL
    private let carpetaDeRegistros: URL
    private let python: URL
    private let lanzador: URL
    private let nombre: String

    private var fase = Fase.inactivo
    private var secreto = ""
    private var versionDelPaquete = ""
    private var tokenPendiente: String?
    private var vivos: [Proceso] = []
    private let servidor = Vigilado()
    private let trabajador = Vigilado()
    private var servidorListo = false
    private var huboListo = false
    private var limiteDeListoPendiente: DispatchWorkItem?
    private var trabajadorEnEspera = false
    private var ultimoIntentoDelTrabajador = Date.distantPast
    private var alDetener: (() -> Void)?
    private var paradaPendiente: DispatchWorkItem?
    private var actividad: NSObjectProtocol?

    init(datos: URL, recursos: URL, registro: @escaping (String) -> Void) {
        self.datos = datos
        self.registro = registro
        instancia = datos.appendingPathComponent("instancia", isDirectory: true)
        carpetaDeRegistros = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Logs", isDirectory: true)
            .appendingPathComponent(datos.lastPathComponent, isDirectory: true)
        python = recursos.appendingPathComponent("python/bin/python3")
        lanzador = recursos.appendingPathComponent("lanzador/lanzador_mac.py")
        nombre = Bundle.main.object(forInfoDictionaryKey: "CFBundleDisplayName") as? String ?? ProcessInfo.processInfo.processName
    }

    func arrancar() {
        guard fase == .inactivo else { return }
        fase = .arrancando
        actividad = ProcessInfo.processInfo.beginActivity(options: .userInitiatedAllowingIdleSystemSleep, reason: "Servidor y tareas de \(nombre)")
        empezar()
    }

    func reintentar() {
        guard fase == .fallido else { return }
        servidor.fallos = 0
        fase = .arrancando
        empezar()
    }

    func alNavegar() {
        if let token = tokenPendiente {
            tokenPendiente = nil
            alToken?(token)
        }
        let pasoElTiempo = Date().timeIntervalSince(ultimoIntentoDelTrabajador) >= ModoCompleto.esperaDelTrabajador
        if fase == .ejecutando && trabajadorEnEspera && pasoElTiempo {
            trabajadorEnEspera = false
            lanzarTrabajador()
        }
    }

    func tokenNuevo() {
        guard fase == .ejecutando else { return }
        correr(["inicializar", "--nuevo-token"], limite: ModoCompleto.limiteDeInicializar) { [weak self] resultado in
            guard let self, self.fase == .ejecutando else { return }
            if resultado.codigo == 0, let token = resultado.token {
                self.alToken?(token)
            } else {
                self.avisar("No se pudo generar el token nuevo. Revisa \(self.rutaVisible("arranque.log")).")
            }
        }
    }

    func detener(_ hecho: @escaping () -> Void) {
        guard fase != .deteniendo else { return }
        fase = .deteniendo
        alDetener = hecho
        servidor.espera?.cancel()
        trabajador.espera?.cancel()
        limiteDeListoPendiente?.cancel()
        if vivos.isEmpty {
            terminarDetencion()
            return
        }
        vivos.forEach { $0.cerrarEntrada() }
        let matarLosRestantes = DispatchWorkItem { [weak self] in
            self?.vivos.forEach { $0.matar() }
        }
        paradaPendiente = matarLosRestantes
        DispatchQueue.main.asyncAfter(deadline: .now() + ModoCompleto.limiteDeParada, execute: matarLosRestantes)
    }

    private func empezar() {
        do {
            try generarSecreto()
            try prepararCarpetas()
        } catch {
            fallar(ModoCompleto.codigoServidorLocal, "No se pudo preparar la carpeta de datos: \(error.localizedDescription)")
            return
        }
        guard let version = leerVersionDelPaquete() else {
            fallar(ModoCompleto.codigoServidorLocal, "No se pudo leer la versión de \(nombre).")
            return
        }
        versionDelPaquete = version
        compararVersionDeDatos()
    }

    private func generarSecreto() throws {
        guard secreto.isEmpty else { return }
        var bytes = [UInt8](repeating: 0, count: 32)
        guard SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes) == errSecSuccess else {
            throw NSError(domain: NSOSStatusErrorDomain, code: Int(errSecAllocate), userInfo: [NSLocalizedDescriptionKey: "no se pudo generar la clave de arranque"])
        }
        secreto = bytes.map { String(format: "%02x", $0) }.joined()
    }

    private func prepararCarpetas() throws {
        let manejador = FileManager.default
        for carpeta in [datos, instancia, datos.appendingPathComponent("copias", isDirectory: true), carpetaDeRegistros] {
            try manejador.createDirectory(at: carpeta, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
            try manejador.setAttributes([.posixPermissions: 0o700], ofItemAtPath: carpeta.path)
        }
        for faltante in [python, lanzador] where !manejador.fileExists(atPath: faltante.path) {
            throw NSError(domain: NSCocoaErrorDomain, code: NSFileNoSuchFileError, userInfo: [NSLocalizedDescriptionKey: "falta \(faltante.lastPathComponent) en el programa"])
        }
        rotarRegistros()
    }

    private func leerVersionDelPaquete() -> String? {
        guard let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String, Agente.versionValida(version) else { return nil }
        return version
    }

    private var rutaDeVersionDeDatos: URL { datos.appendingPathComponent("version-datos") }

    private func compararVersionDeDatos() {
        guard FileManager.default.fileExists(atPath: rutaDeVersionDeDatos.path) else {
            prepararInstancia(versionDeDatos: nil)
            return
        }
        let guardada: String
        do {
            guardada = try String(contentsOf: rutaDeVersionDeDatos, encoding: .utf8).trimmingCharacters(in: .whitespacesAndNewlines)
        } catch {
            fallar(ModoCompleto.codigoServidorLocal, "No se pudo leer la versión de los datos en \(rutaVisible("version-datos", en: datos)): \(error.localizedDescription)")
            return
        }
        switch Local.compararVersiones(guardada, versionDelPaquete) {
        case .orderedDescending:
            fallar(Codigos.datosMasNuevos, "Estos datos son de una versión más nueva de \(nombre) (\(guardada)). Instala esa versión o una más nueva.")
        case nil:
            fallar(ModoCompleto.codigoServidorLocal, "No se pudo leer la versión de los datos en \(rutaVisible("version-datos", en: datos)).")
        default:
            prepararInstancia(versionDeDatos: guardada)
        }
    }

    private func prepararInstancia(versionDeDatos: String?) {
        if FileManager.default.fileExists(atPath: instancia.appendingPathComponent("configuracion.json").path) {
            actualizarInstancia(desde: versionDeDatos)
        } else {
            inicializarInstancia()
        }
    }

    private func inicializarInstancia() {
        avance("Preparando los datos…")
        correr(["inicializar", "--sin-https"], limite: ModoCompleto.limiteDeInicializar) { [weak self] resultado in
            guard let self, self.fase == .arrancando else { return }
            guard resultado.codigo == 0 else {
                self.fallar(ModoCompleto.codigoServidorLocal, "No se pudieron preparar los datos. Revisa \(self.rutaVisible("arranque.log")).")
                return
            }
            self.tokenPendiente = resultado.token
            self.migrar(copia: nil)
        }
    }

    private func actualizarInstancia(desde versionDeDatos: String?) {
        guard versionDeDatos != versionDelPaquete else {
            lanzarServidor()
            return
        }
        guard versionDeDatos != nil else {
            migrar(copia: nil)
            return
        }
        avance("Guardando una copia antes de actualizar…")
        copiarInstancia { [weak self] resultado in
            guard let self, self.fase == .arrancando else { return }
            switch resultado {
            case .failure(let error):
                self.fallar(ModoCompleto.codigoServidorLocal, "No se pudo guardar una copia de los datos: \(error.localizedDescription)")
            case .success(let copia):
                self.respaldar(copia: copia)
            }
        }
    }

    private func copiarInstancia(_ alTerminar: @escaping (Result<URL, Error>) -> Void) {
        let origen = instancia
        let destino = datos.appendingPathComponent("copias", isDirectory: true)
            .appendingPathComponent(Self.marcaDeTiempo(), isDirectory: true)
        DispatchQueue.global(qos: .utility).async {
            let resultado = Result { try Self.copiar(origen, dentroDe: destino) }
            DispatchQueue.main.async { alTerminar(resultado) }
        }
    }

    private static func marcaDeTiempo() -> String {
        let formato = DateFormatter()
        formato.locale = Locale(identifier: "en_US_POSIX")
        formato.dateFormat = "yyyyMMdd-HHmmss"
        return formato.string(from: Date())
    }

    private static func copiar(_ origen: URL, dentroDe carpeta: URL) throws -> URL {
        let manejador = FileManager.default
        try manejador.createDirectory(at: carpeta, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        let copia = carpeta.appendingPathComponent("instancia", isDirectory: true)
        try manejador.copyItem(at: origen, to: copia)
        guard try sumaDeTamanos(origen) == sumaDeTamanos(copia) else {
            throw NSError(domain: NSCocoaErrorDomain, code: NSFileWriteUnknownError, userInfo: [NSLocalizedDescriptionKey: "la copia en \(copia.path) no coincide con el original"])
        }
        return copia
    }

    private static func sumaDeTamanos(_ carpeta: URL) throws -> Int {
        let claves: [URLResourceKey] = [.fileSizeKey, .isRegularFileKey]
        guard let recorrido = FileManager.default.enumerator(at: carpeta, includingPropertiesForKeys: claves) else { return 0 }
        var total = 0
        for case let archivo as URL in recorrido {
            let valores = try archivo.resourceValues(forKeys: Set(claves))
            if valores.isRegularFile == true {
                total += valores.fileSize ?? 0
            }
        }
        return total
    }

    private func respaldar(copia: URL) {
        correr(["respaldar", "--si-hay-carpeta"], limite: ModoCompleto.limiteDeRespaldo) { [weak self] resultado in
            guard let self, self.fase == .arrancando else { return }
            if resultado.codigo != 0 {
                self.avisar("El respaldo cifrado antes de actualizar falló; se guardó una copia local.")
            }
            self.migrar(copia: copia)
        }
    }

    private func migrar(copia: URL?) {
        avance("Actualizando la base de datos…")
        correr(["migrate", "--noinput"], limite: ModoCompleto.limiteDeMigracion) { [weak self] resultado in
            guard let self, self.fase == .arrancando else { return }
            guard resultado.codigo == 0 else {
                let guardados = copia ?? self.instancia
                self.fallar(ModoCompleto.codigoServidorLocal, "No se pudo actualizar la base de datos. Tus datos están en \(guardados.path).")
                return
            }
            do {
                try self.guardarVersionDeDatos()
            } catch {
                self.fallar(ModoCompleto.codigoServidorLocal, "No se pudo guardar la versión de los datos: \(error.localizedDescription)")
                return
            }
            self.lanzarServidor()
        }
    }

    private func guardarVersionDeDatos() throws {
        try Data((versionDelPaquete + "\n").utf8).write(to: rutaDeVersionDeDatos, options: .atomic)
        try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: rutaDeVersionDeDatos.path)
    }

    private func lanzarServidor() {
        guard fase == .arrancando || fase == .ejecutando else { return }
        avance("Iniciando el sistema…")
        servidor.espera = nil
        servidor.inicio = Date()
        servidorListo = false
        let proceso = crearProceso(["servidor"], registro: "servidor.log")
        servidor.proceso = proceso
        proceso.alRenglon = { [weak self, weak proceso] renglon in
            DispatchQueue.main.async {
                if let proceso { self?.alRenglonDelServidor(renglon, de: proceso) }
            }
        }
        proceso.alTerminar = { [weak self, weak proceso] codigo, ultimos in
            DispatchQueue.main.async {
                if let proceso { self?.servidorTermino(codigo, ultimos, de: proceso) }
            }
        }
        guard iniciar(proceso, entrada: secreto + "\n") else {
            servidor.proceso = nil
            servidorNoArranco()
            return
        }
        let limite = DispatchWorkItem { [weak self, weak proceso] in
            guard let self, let proceso, self.servidor.proceso === proceso, !self.servidorListo else { return }
            self.registro("El servidor no avisó que estaba listo a tiempo.")
            proceso.matar()
        }
        limiteDeListoPendiente = limite
        DispatchQueue.main.asyncAfter(deadline: .now() + ModoCompleto.limiteDeListo, execute: limite)
    }

    private func alRenglonDelServidor(_ renglon: String, de proceso: Proceso) {
        guard fase != .deteniendo, servidor.proceso === proceso, !servidorListo, let puerto = Local.lineaListo(renglon) else { return }
        servidorListo = true
        huboListo = true
        limiteDeListoPendiente?.cancel()
        fase = .ejecutando
        alListo?(OrigenPermitido.local(puerto: puerto), secreto)
        let trabajadorDisponible = trabajador.fallos < ModoCompleto.esperasDeReinicio.count
        if trabajadorDisponible && trabajador.proceso == nil && trabajador.espera == nil && !trabajadorEnEspera {
            lanzarTrabajador()
        }
    }

    private func servidorTermino(_ codigo: Int32, _ ultimos: [String], de proceso: Proceso) {
        quitarDeLosVivos(proceso)
        guard servidor.proceso === proceso else { return }
        servidor.proceso = nil
        limiteDeListoPendiente?.cancel()
        guard fase != .deteniendo else { return }
        registrarFinInesperado("servidor", codigo, ultimos)
        if huboListo {
            programarReinicioDelServidor()
        } else {
            servidorNoArranco()
        }
    }

    private func servidorNoArranco() {
        fallar(ModoCompleto.codigoServidorLocal, "El sistema no arrancó. Revisa \(rutaVisible("servidor.log")).")
    }

    private func programarReinicioDelServidor() {
        guard let espera = siguienteEspera(de: servidor) else {
            fallar(ModoCompleto.codigoServidorLocal, "El sistema se detuvo varias veces. Revisa \(rutaVisible("servidor.log")).")
            return
        }
        avance("El sistema se detuvo; volviendo a arrancar…")
        let reinicio = DispatchWorkItem { [weak self] in self?.lanzarServidor() }
        servidor.espera = reinicio
        DispatchQueue.main.asyncAfter(deadline: .now() + espera, execute: reinicio)
    }

    private func lanzarTrabajador() {
        guard fase == .ejecutando else { return }
        trabajador.espera = nil
        trabajador.inicio = Date()
        ultimoIntentoDelTrabajador = Date()
        let proceso = crearProceso(["trabajador"], registro: "trabajador.log")
        trabajador.proceso = proceso
        proceso.alTerminar = { [weak self, weak proceso] codigo, ultimos in
            DispatchQueue.main.async {
                if let proceso { self?.trabajadorTermino(codigo, ultimos, de: proceso) }
            }
        }
        if !iniciar(proceso, entrada: nil) {
            trabajador.proceso = nil
            programarReinicioDelTrabajador()
        }
    }

    private func trabajadorTermino(_ codigo: Int32, _ ultimos: [String], de proceso: Proceso) {
        quitarDeLosVivos(proceso)
        guard trabajador.proceso === proceso else { return }
        trabajador.proceso = nil
        guard fase != .deteniendo else { return }
        if codigo == 1 && ultimos.contains(where: { $0.contains(ModoCompleto.sinConfigurar) }) {
            trabajadorEnEspera = true
            registro("Las tareas automáticas esperan a que termine el asistente.")
            return
        }
        registrarFinInesperado("trabajador", codigo, ultimos)
        programarReinicioDelTrabajador()
    }

    private func programarReinicioDelTrabajador() {
        guard let espera = siguienteEspera(de: trabajador) else {
            avisar("Las tareas automáticas (cargos, respaldos, cortes) se detuvieron. Cierra y vuelve a abrir \(nombre).")
            return
        }
        let reinicio = DispatchWorkItem { [weak self] in self?.lanzarTrabajador() }
        trabajador.espera = reinicio
        DispatchQueue.main.asyncAfter(deadline: .now() + espera, execute: reinicio)
    }

    private func siguienteEspera(de hijo: Vigilado) -> TimeInterval? {
        if Date().timeIntervalSince(hijo.inicio) >= ModoCompleto.horaSinFallos {
            hijo.fallos = 0
        }
        guard hijo.fallos < ModoCompleto.esperasDeReinicio.count else { return nil }
        defer { hijo.fallos += 1 }
        return ModoCompleto.esperasDeReinicio[hijo.fallos]
    }

    private func registrarFinInesperado(_ hijo: String, _ codigo: Int32, _ ultimos: [String]) {
        registro("El \(hijo) terminó con código \(codigo). Últimos renglones: " + ultimos.joined(separator: " | "))
    }

    private func crearProceso(_ orden: [String], registro archivo: String) -> Proceso {
        let entorno = [
            "HOME": NSHomeDirectory(),
            "PATH": "/usr/bin:/bin",
            "LANG": "es_MX.UTF-8",
            "COBRO_INSTANCIA": instancia.path,
        ]
        return Proceso(
            ejecutable: python,
            argumentos: ["-E", "-s", "-B", "-X", "utf8", lanzador.path] + orden,
            entorno: entorno,
            carpeta: datos,
            registro: carpetaDeRegistros.appendingPathComponent(archivo),
            ocultar: { Local.lineaToken($0) != nil }
        )
    }

    private func iniciar(_ proceso: Proceso, entrada: String?) -> Bool {
        do {
            try proceso.iniciar(entrada: entrada)
            vivos.append(proceso)
            return true
        } catch {
            registro("No se pudo iniciar un proceso de Python: \(error.localizedDescription)")
            return false
        }
    }

    private func quitarDeLosVivos(_ proceso: Proceso) {
        vivos.removeAll { $0 === proceso }
        if fase == .deteniendo && vivos.isEmpty {
            terminarDetencion()
        }
    }

    private func terminarDetencion() {
        paradaPendiente?.cancel()
        if let actividad {
            ProcessInfo.processInfo.endActivity(actividad)
            self.actividad = nil
        }
        let hecho = alDetener
        alDetener = nil
        hecho?()
    }

    private func correr(_ orden: [String], limite: TimeInterval, alTerminar: @escaping (Resultado) -> Void) {
        guard fase != .deteniendo else { return }
        var token: String?
        let proceso = crearProceso(["manage"] + orden, registro: "arranque.log")
        proceso.alRenglon = { renglon in
            DispatchQueue.main.async {
                if let encontrado = Local.lineaToken(renglon) { token = encontrado }
            }
        }
        let limiteDelPaso = DispatchWorkItem { [weak self, weak proceso] in
            self?.registro("El paso \(orden.joined(separator: " ")) superó su límite de \(Int(limite)) s.")
            proceso?.matar()
        }
        proceso.alTerminar = { [weak self, weak proceso] codigo, _ in
            DispatchQueue.main.async {
                limiteDelPaso.cancel()
                if let proceso { self?.quitarDeLosVivos(proceso) }
                alTerminar(Resultado(codigo: codigo, token: token))
            }
        }
        guard iniciar(proceso, entrada: nil) else {
            alTerminar(Resultado(codigo: -1, token: nil))
            return
        }
        proceso.cerrarEntrada()
        DispatchQueue.main.asyncAfter(deadline: .now() + limite, execute: limiteDelPaso)
    }

    private func fallar(_ codigo: Int32, _ texto: String) {
        guard fase != .deteniendo else { return }
        fase = .fallido
        registro(texto)
        alFallar?(codigo, texto)
    }

    private func avance(_ texto: String) {
        alAvance?(texto)
    }

    private func avisar(_ texto: String) {
        registro(texto)
        DispatchQueue.main.async { [nombre] in
            let alerta = NSAlert()
            alerta.messageText = nombre
            alerta.informativeText = texto
            alerta.alertStyle = .warning
            alerta.runModal()
        }
    }

    private func rutaVisible(_ archivo: String, en carpeta: URL? = nil) -> String {
        let ruta = (carpeta ?? carpetaDeRegistros).appendingPathComponent(archivo).path
        return (ruta as NSString).abbreviatingWithTildeInPath
    }

    private func rotarRegistros() {
        let manejador = FileManager.default
        for archivo in ModoCompleto.registrosDeHijos {
            let actual = carpetaDeRegistros.appendingPathComponent(archivo)
            let atributos = try? manejador.attributesOfItem(atPath: actual.path)
            guard let tamano = atributos?[.size] as? UInt64, tamano > ModoCompleto.tamanoDeRotacion else { continue }
            do {
                try rotar(actual)
            } catch {
                registro("No se pudo rotar \(archivo): \(error.localizedDescription)")
            }
        }
    }

    private func rotar(_ actual: URL) throws {
        let manejador = FileManager.default
        let numerado = { (numero: Int) in URL(fileURLWithPath: actual.path + ".\(numero)") }
        if manejador.fileExists(atPath: numerado(ModoCompleto.copiasDeRegistro).path) {
            try manejador.removeItem(at: numerado(ModoCompleto.copiasDeRegistro))
        }
        for numero in stride(from: ModoCompleto.copiasDeRegistro - 1, through: 1, by: -1) where manejador.fileExists(atPath: numerado(numero).path) {
            try manejador.moveItem(at: numerado(numero), to: numerado(numero + 1))
        }
        try manejador.moveItem(at: actual, to: numerado(1))
    }
}
