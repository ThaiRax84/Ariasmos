import Foundation

public enum TipoMensaje {
    case elegirCarpeta
    case darPermiso
    case abrirWhatsapp
    case copiarImagen
}

public struct MensajePuente {
    public let tipo: TipoMensaje
    public let id: String
    public let ruta: String?
    public let direccion: String?
    public let imagen: Data?
}

public enum Puente {
    public static let largoMaximo = 1024
    public static let largoMaximoEnlace = 4400
    public static let largoMaximoImagen = Whatsapp.largoMaximoDatos + 200
    private static let largoMaximoId = 32

    public static func idParaRechazar(_ json: String?, origen: String?, permitido: OrigenPermitido, principal: Bool, documentoVerificado: Bool) -> String? {
        guard let objeto = leer(json, origen: origen, permitido: permitido, principal: principal, documentoVerificado: documentoVerificado),
              let id = objeto["id"]?.comoCadena, idValido(id) else {
            return nil
        }
        return id
    }

    public static func validar(_ json: String?, origen: String?, permitido: OrigenPermitido, principal: Bool, documentoVerificado: Bool) -> MensajePuente? {
        guard let json, let objeto = leer(json, origen: origen, permitido: permitido, principal: principal, documentoVerificado: documentoVerificado),
              let id = objeto["id"]?.comoCadena, idValido(id) else {
            return nil
        }
        let largo = json.utf16.count
        switch objeto["tipo"]?.comoCadena {
        case "abrir_whatsapp" where objeto.count == 3 && largo <= largoMaximoEnlace:
            guard let direccion = objeto["url"]?.comoCadena, Whatsapp.enlaceValido(direccion) else {
                return nil
            }
            return MensajePuente(tipo: .abrirWhatsapp, id: id, ruta: nil, direccion: direccion, imagen: nil)
        case "copiar_imagen" where objeto.count == 3:
            guard let imagen = Whatsapp.decodificarImagen(objeto["datos"]?.comoCadena) else {
                return nil
            }
            return MensajePuente(tipo: .copiarImagen, id: id, ruta: nil, direccion: nil, imagen: imagen)
        case "elegir_carpeta" where objeto.count == 2 && largo <= largoMaximo:
            return MensajePuente(tipo: .elegirCarpeta, id: id, ruta: nil, direccion: nil, imagen: nil)
        case "dar_permiso" where objeto.count == 3 && largo <= largoMaximo:
            guard let ruta = objeto["ruta"]?.comoCadena, Rutas.esCarpetaLocal(ruta) else {
                return nil
            }
            return MensajePuente(tipo: .darPermiso, id: id, ruta: ruta, direccion: nil, imagen: nil)
        default:
            return nil
        }
    }

    public static func idValido(_ id: String?) -> Bool {
        guard let id, !id.isEmpty, id.utf16.count <= largoMaximoId else {
            return false
        }
        return id.utf8.allSatisfy { ($0 >= 0x61 && $0 <= 0x7A) || ($0 >= 0x41 && $0 <= 0x5A) || ($0 >= 0x30 && $0 <= 0x39) }
    }

    public static func respuestaCarpeta(_ id: String, _ ruta: String?) -> String {
        "{\"id\":\(Json.texto(id)),\"ruta\":\(Json.texto(ruta ?? ""))}"
    }

    public static func respuestaPermiso(_ id: String) -> String {
        "{\"id\":\(Json.texto(id))}"
    }

    public static func respuestaResultado(_ id: String, _ correcto: Bool) -> String {
        "{\"id\":\(Json.texto(id)),\"ok\":\(correcto)}"
    }

    public static func respuestaRechazo(_ id: String, _ motivo: String) -> String {
        "{\"id\":\(Json.texto(id)),\"ok\":false,\"motivo\":\(Json.texto(motivo))}"
    }

    private static func leer(_ json: String?, origen: String?, permitido: OrigenPermitido, principal: Bool, documentoVerificado: Bool) -> [String: ValorJson]? {
        guard principal, documentoVerificado, Direcciones.permitida(origen, permitido), let json, json.utf16.count <= largoMaximoImagen else {
            return nil
        }
        return try? Json.objetoPlano(json)
    }
}
