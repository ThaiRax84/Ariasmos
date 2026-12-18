import Security
import WebKit
import AriesNucleo

enum Certificado {
    static func hoja(de confianza: SecTrust) -> [UInt8]? {
        guard let cadena = SecTrustCopyCertificateChain(confianza) as? [SecCertificate], let primero = cadena.first else {
            return nil
        }
        return Array(SecCertificateCopyData(primero) as Data)
    }

    static func responder(_ desafio: URLAuthenticationChallenge, conexion: Conexion?, registro: (String) -> Void) -> (URLSession.AuthChallengeDisposition, URLCredential?) {
        let espacio = desafio.protectionSpace
        guard let conexion, espacio.authenticationMethod == NSURLAuthenticationMethodServerTrust, let confianza = espacio.serverTrust,
              espacio.host.lowercased() == conexion.direccion, espacio.port == conexion.puerto,
              Huella.coincide(hoja(de: confianza), conexion.huella) else {
            registro("Certificado rechazado para \(espacio.host):\(espacio.port)")
            return (.cancelAuthenticationChallenge, nil)
        }
        return (.useCredential, URLCredential(trust: confianza))
    }

    @MainActor
    static func documentoCorrecto(_ vista: WKWebView, origen: OrigenPermitido, conexion: Conexion?) -> Bool {
        guard Direcciones.permitida(vista.url, origen) else {
            return false
        }
        guard let conexion else {
            return origen.esquema == "http" && origen.host == "127.0.0.1"
        }
        guard let confianza = vista.serverTrust else {
            return false
        }
        return Huella.coincide(hoja(de: confianza), conexion.huella)
    }
}
