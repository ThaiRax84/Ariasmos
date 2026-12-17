import XCTest
import AriesNucleo

final class PruebasArranque: XCTestCase {
    private func ms(_ milisegundos: Double) -> TimeInterval {
        milisegundos / 1000
    }

    func testMientrasCargaNoMuestraLaVentanaYEsperaHastaElMaximo() {
        let paso = Arranque.decidir(estado: .cargando, transcurrido: ms(500), verificar: false, ventanaVisible: false)
        XCTAssertEqual(paso.accion, .esperar)
        XCTAssertEqual(paso.espera, Arranque.maximoSplash - ms(500), accuracy: 0.0001)
    }

    func testListaAntesDelMinimoEsperaLoQueFalta() {
        let paso = Arranque.decidir(estado: .lista, transcurrido: ms(200), verificar: false, ventanaVisible: false)
        XCTAssertEqual(paso.accion, .esperar)
        XCTAssertEqual(paso.espera, 1.0, accuracy: 0.0001)
    }

    func testListaDespuesDelMinimoMuestraEnSeguida() {
        XCTAssertEqual(Arranque.decidir(estado: .lista, transcurrido: ms(1200), verificar: false, ventanaVisible: false).accion, .mostrar)
        XCTAssertEqual(Arranque.decidir(estado: .lista, transcurrido: ms(5000), verificar: false, ventanaVisible: false).accion, .mostrar)
    }

    func testErrorTambienRespetaElMinimoYLuegoMuestraLaVentana() {
        XCTAssertEqual(Arranque.decidir(estado: .error, transcurrido: ms(100), verificar: false, ventanaVisible: false).accion, .esperar)
        XCTAssertEqual(Arranque.decidir(estado: .error, transcurrido: ms(1300), verificar: false, ventanaVisible: false).accion, .mostrar)
    }

    func testSiLaCargaTardaDemasiadoMuestraLaVentanaConSuAviso() {
        XCTAssertEqual(Arranque.decidir(estado: .cargando, transcurrido: Arranque.maximoSplash, verificar: false, ventanaVisible: false).accion, .mostrar)
    }

    func testTiempoNegativoCuentaComoCero() {
        let paso = Arranque.decidir(estado: .lista, transcurrido: ms(-50), verificar: false, ventanaVisible: false)
        XCTAssertEqual(paso.accion, .esperar)
        XCTAssertEqual(paso.espera, Arranque.minimoSplash, accuracy: 0.0001)
    }

    func testConLaVentanaVisibleNoHaceNada() {
        for estado in EstadoArranque.allCases {
            XCTAssertEqual(Arranque.decidir(estado: estado, transcurrido: ms(0), verificar: false, ventanaVisible: true).accion, .nada)
            XCTAssertEqual(Arranque.decidir(estado: estado, transcurrido: ms(60000), verificar: false, ventanaVisible: true).accion, .nada)
        }
    }

    func testAlVerificarNuncaMuestraLaVentana() {
        for estado in EstadoArranque.allCases {
            XCTAssertEqual(Arranque.decidir(estado: estado, transcurrido: ms(0), verificar: true, ventanaVisible: false).accion, .nada)
            XCTAssertEqual(Arranque.decidir(estado: estado, transcurrido: ms(60000), verificar: true, ventanaVisible: false).accion, .nada)
        }
    }

    func testElMinimoEsBreveYMenorQueElMaximo() {
        XCTAssertGreaterThanOrEqual(Arranque.minimoSplash * 1000, 800)
        XCTAssertLessThanOrEqual(Arranque.minimoSplash * 1000, 1500)
        XCTAssertLessThan(Arranque.minimoSplash, Arranque.maximoSplash)
    }

    func testOtraInstanciaDuranteElSplashTraeElSplashYNoLaVentana() {
        XCTAssertEqual(Arranque.alPedirFrente(ventanaVisible: false, splashAbierto: true), .splash)
    }

    func testOtraInstanciaConLaVentanaVisibleTraeLaVentana() {
        XCTAssertEqual(Arranque.alPedirFrente(ventanaVisible: true, splashAbierto: true), .ventana)
        XCTAssertEqual(Arranque.alPedirFrente(ventanaVisible: true, splashAbierto: false), .ventana)
    }

    func testOtraInstanciaSinNadaVisibleNoMuestraNada() {
        XCTAssertEqual(Arranque.alPedirFrente(ventanaVisible: false, splashAbierto: false), .nada)
    }

    func testCerrarElSplashAntesDeTiempoCierraElPrograma() {
        XCTAssertTrue(Arranque.cerrarAlCancelarSplash(ventanaVisible: false))
        XCTAssertFalse(Arranque.cerrarAlCancelarSplash(ventanaVisible: true))
    }

    func testLosArgumentosSoloAdmitenLoPrevisto() {
        XCTAssertEqual(Argumentos.leer([]), Argumentos(verificar: false, modo: nil, datos: nil))
        XCTAssertEqual(Argumentos.leer(["--verificar"]), Argumentos(verificar: true, modo: nil, datos: nil))
        XCTAssertEqual(
            Argumentos.leer(["--verificar", "--modo", "completo", "--datos", "/tmp/a"]),
            Argumentos(verificar: true, modo: .completo, datos: "/tmp/a")
        )
        let invalidos: [[String]] = [
            ["--modo", "ventana"], ["--datos", "/tmp/a"], ["--verificar", "--modo", "otro"], ["--verificar", "--modo"],
            ["--verificar", "--datos", "relativa"], ["--verificar", "--verificar"], ["--verificar", "--modo", "ventana", "--modo", "ventana"],
            ["--otra"], ["-NSDocumentRevisionsDebugMode", "YES"],
        ]
        for argumentos in invalidos {
            XCTAssertNil(Argumentos.leer(argumentos), "\(argumentos)")
        }
    }
}
