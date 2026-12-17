import Foundation

public enum Rutas {
    public static let largoMinimo = 2
    public static let largoMaximo = 1024
    private static let carpetasDeLibreriaPermitidas = ["Mobile Documents", "CloudStorage"]

    public static var hogarDelUsuario: String {
        NSHomeDirectory()
    }

    public static func esCarpetaLocal(_ ruta: String?, hogar: String = Rutas.hogarDelUsuario) -> Bool {
        guard let ruta, ruta.hasPrefix("/"), (largoMinimo...largoMaximo).contains(ruta.utf16.count),
              !ruta.unicodeScalars.contains(where: { $0.value < 0x20 || $0.value == 0x7F }) else {
            return false
        }
        let segmentos = ruta.dropFirst().split(separator: "/", omittingEmptySubsequences: false)
        let sinSegmentosRaros = !segmentos.contains { $0.isEmpty || $0 == "." || $0 == ".." }
        return sinSegmentosRaros && esDelHogarOExterna(ruta, segmentos: segmentos, hogar: hogar) && !estaEnLibreria(ruta, hogar: hogar)
    }

    public static func tocaProtegida(_ ruta: String, protegidas: [String]) -> Bool {
        protegidas.contains { protegida in
            esIgualOInterior(ruta, de: protegida) || esIgualOInterior(protegida, de: ruta)
        }
    }

    private static func esDelHogarOExterna(_ ruta: String, segmentos: [Substring], hogar: String) -> Bool {
        let base = quitarBarraFinal(hogar)
        if !base.isEmpty && ruta.hasPrefix(base + "/") {
            return true
        }
        return segmentos.count >= 3 && segmentos[0] == "Volumes"
    }

    private static func estaEnLibreria(_ ruta: String, hogar: String) -> Bool {
        let libreria = quitarBarraFinal(hogar).lowercased() + "/library"
        let minusculas = ruta.lowercased()
        guard minusculas == libreria || minusculas.hasPrefix(libreria + "/") else {
            return false
        }
        return !carpetasDeLibreriaPermitidas.contains { minusculas.hasPrefix(libreria + "/" + $0.lowercased() + "/") }
    }

    private static func esIgualOInterior(_ ruta: String, de base: String) -> Bool {
        let limpia = quitarBarraFinal(base)
        return ruta == limpia || ruta.hasPrefix(limpia + "/")
    }

    private static func quitarBarraFinal(_ ruta: String) -> String {
        ruta.hasSuffix("/") ? String(ruta.dropLast()) : ruta
    }
}
