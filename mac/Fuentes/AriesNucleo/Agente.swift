public enum Agente {
    public static func sufijo(_ version: String, principal: Bool) -> String {
        "Ariasmos/" + version + (principal ? " principal" : " adicional")
    }

    public static func versionValida(_ version: String?) -> Bool {
        guard let version else {
            return false
        }
        let partes = version.split(separator: ".", omittingEmptySubsequences: false)
        return partes.count == 3 && partes.allSatisfy { parte in
            (1...5).contains(parte.utf8.count) && parte.utf8.allSatisfy { $0 >= 0x30 && $0 <= 0x39 }
        }
    }
}
