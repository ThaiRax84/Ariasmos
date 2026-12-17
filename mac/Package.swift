// swift-tools-version:5.9
import PackageDescription

let paquete = Package(
    name: "Aries",
    platforms: [.macOS(.v13)],
    targets: [
        .target(name: "AriesNucleo", path: "Fuentes/AriesNucleo"),
        .executableTarget(name: "Aries", dependencies: ["AriesNucleo"], path: "Fuentes/Aries"),
        .testTarget(name: "AriesNucleoPruebas", dependencies: ["AriesNucleo"], path: "Pruebas/AriesNucleoPruebas"),
    ]
)
