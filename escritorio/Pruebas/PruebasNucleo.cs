using System;
using System.IO;
using System.Text;
using Ariasmos.Nucleo;
using Xunit;

namespace Ariasmos.Pruebas
{
    public class PruebasConexion
    {
        private const string HuellaAbc = "BA7816BF8F01CFEA414140DE5DAE2223B00361A396177A9CB410FF61F20015AD";

        private static string Archivo(string direccion = "servidor", string puerto = "443", string huella = HuellaAbc, string extra = "")
        {
            return "{\"producto\": \"ariasmos\", \"formato\": 1, \"direccion\": \"" + direccion + "\", \"puerto\": " + puerto + ", \"huella\": \"" + huella + "\"" + extra + "}";
        }

        private static Conexion Leer(string texto)
        {
            return Conexion.Desde(Encoding.UTF8.GetBytes(texto));
        }

        [Fact]
        public void LeeUnArchivoCorrecto()
        {
            var conexion = Leer(Archivo());
            Assert.Equal("servidor", conexion.Direccion);
            Assert.Equal(443, conexion.Puerto);
            Assert.Equal(HuellaAbc, conexion.HuellaTexto);
            Assert.Equal("https://servidor/", conexion.Inicio.AbsoluteUri);
            Assert.Equal("https://servidor", conexion.Origen);
        }

        [Fact]
        public void PuertoDistintoQuedaEnElOrigen()
        {
            var conexion = Leer(Archivo("192.168.1.20", "8443"));
            Assert.Equal("https://192.168.1.20:8443/", conexion.Inicio.AbsoluteUri);
            Assert.Equal("https://192.168.1.20:8443", conexion.Origen);
        }

        [Fact]
        public void AceptaMarcaDeOrdenDeBytes()
        {
            var bytes = Encoding.UTF8.GetPreamble();
            var cuerpo = Encoding.UTF8.GetBytes(Archivo());
            var todo = new byte[bytes.Length + cuerpo.Length];
            bytes.CopyTo(todo, 0);
            cuerpo.CopyTo(todo, bytes.Length);
            Assert.Equal("servidor", Conexion.Desde(todo).Direccion);
        }

        [Theory]
        [InlineData(", \"otro\": \"x\"")]
        [InlineData(", \"producto\": \"ariasmos\"")]
        public void RechazaCamposDeMasORepetidos(string extra)
        {
            Assert.Throws<ErrorFormato>(() => Leer(Archivo(extra: extra)));
        }

        [Fact]
        public void RechazaCamposDeMenos()
        {
            Assert.Throws<ErrorFormato>(() => Leer("{\"producto\": \"ariasmos\", \"formato\": 1, \"direccion\": \"servidor\", \"puerto\": 443}"));
        }

        [Theory]
        [InlineData("{\"producto\": \"otro\", \"formato\": 1, \"direccion\": \"servidor\", \"puerto\": 443, \"huella\": \"" + HuellaAbc + "\"}")]
        [InlineData("{\"producto\": \"ariasmos\", \"formato\": 2, \"direccion\": \"servidor\", \"puerto\": 443, \"huella\": \"" + HuellaAbc + "\"}")]
        [InlineData("{\"producto\": \"ariasmos\", \"formato\": \"1\", \"direccion\": \"servidor\", \"puerto\": 443, \"huella\": \"" + HuellaAbc + "\"}")]
        [InlineData("{\"producto\": \"ariasmos\", \"formato\": 1, \"direccion\": \"servidor\", \"puerto\": \"443\", \"huella\": \"" + HuellaAbc + "\"}")]
        [InlineData("{\"producto\": \"ariasmos\", \"formato\": 1, \"direccion\": \"servidor\", \"puerto\": 443.0, \"huella\": \"" + HuellaAbc + "\"}")]
        [InlineData("{\"producto\": \"ariasmos\", \"formato\": 1, \"direccion\": [\"servidor\"], \"puerto\": 443, \"huella\": \"" + HuellaAbc + "\"}")]
        [InlineData("{\"producto\": \"ariasmos\", \"formato\": 1, \"direccion\": \"servidor\", \"puerto\": 443, \"huella\": \"" + HuellaAbc + "\"} x")]
        [InlineData("[]")]
        [InlineData("")]
        public void RechazaFormatosIncorrectos(string texto)
        {
            Assert.Throws<ErrorFormato>(() => Leer(texto));
        }

        [Theory]
        [InlineData("0")]
        [InlineData("65536")]
        [InlineData("-443")]
        [InlineData("0443")]
        public void RechazaPuertosInvalidos(string puerto)
        {
            Assert.Throws<ErrorFormato>(() => Leer(Archivo(puerto: puerto)));
        }

        [Theory]
        [InlineData("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")]
        [InlineData("BA:78:16:BF")]
        [InlineData("BA7816BF8F01CFEA414140DE5DAE2223B00361A396177A9CB410FF61F20015")]
        [InlineData("ZZ7816BF8F01CFEA414140DE5DAE2223B00361A396177A9CB410FF61F20015AD")]
        public void RechazaHuellasInvalidas(string huella)
        {
            Assert.Throws<ErrorFormato>(() => Leer(Archivo(huella: huella)));
        }

        [Theory]
        [InlineData("Servidor")]
        [InlineData("servidor.")]
        [InlineData("-servidor")]
        [InlineData("serv idor")]
        [InlineData("serv_idor")]
        [InlineData("256.1.1.1")]
        [InlineData("1.2.3")]
        [InlineData("192.168.001.1")]
        [InlineData("evil.com/x")]
        [InlineData("user@servidor")]
        [InlineData("[::1]")]
        [InlineData("")]
        public void RechazaDireccionesInvalidas(string direccion)
        {
            Assert.Throws<ErrorFormato>(() => Leer(Archivo(direccion: direccion)));
        }

        [Fact]
        public void RechazaArchivosGrandes()
        {
            var texto = Archivo(extra: ", \"relleno\": \"" + new string('a', Conexion.TamanoMaximo) + "\"");
            Assert.Throws<ErrorFormato>(() => Leer(texto));
        }

        [Fact]
        public void RechazaUtf8Invalido()
        {
            var bytes = Encoding.UTF8.GetBytes(Archivo());
            bytes[30] = 0xFF;
            Assert.Throws<ErrorFormato>(() => Conexion.Desde(bytes));
        }

        [Fact]
        public void LeeDesdeDisco()
        {
            string ruta = Path.GetTempFileName();
            try
            {
                File.WriteAllText(ruta, Archivo("localhost", "9443"));
                var conexion = Conexion.Leer(ruta);
                Assert.Equal("localhost", conexion.Direccion);
                Assert.Equal(9443, conexion.Puerto);
            }
            finally
            {
                File.Delete(ruta);
            }
        }

        [Fact]
        public void IdaYVuelta()
        {
            var conexion = Leer(Archivo("caja-1", "8443"));
            var otra = Leer(conexion.AJson());
            Assert.Equal(conexion.Direccion, otra.Direccion);
            Assert.Equal(conexion.Puerto, otra.Puerto);
            Assert.Equal(conexion.HuellaTexto, otra.HuellaTexto);
        }
    }

    public class PruebasHuella
    {
        private static readonly byte[] Abc = Encoding.ASCII.GetBytes("abc");
        private const string HuellaAbc = "BA7816BF8F01CFEA414140DE5DAE2223B00361A396177A9CB410FF61F20015AD";

        [Fact]
        public void CalculaSha256()
        {
            Assert.Equal(HuellaAbc, Huella.ATexto(Huella.Sha256(Abc)));
        }

        [Fact]
        public void ComparaContraLaEsperada()
        {
            Assert.True(Huella.Coincide(Abc, Huella.DesdeTexto(HuellaAbc)));
            Assert.False(Huella.Coincide(Encoding.ASCII.GetBytes("abd"), Huella.DesdeTexto(HuellaAbc)));
            Assert.False(Huella.Coincide(new byte[0], Huella.DesdeTexto(HuellaAbc)));
            Assert.False(Huella.Coincide(Abc, new byte[31]));
            Assert.False(Huella.Coincide(null, Huella.DesdeTexto(HuellaAbc)));
        }

        [Fact]
        public void LeeElCertificadoDeUnPem()
        {
            string pem = "-----BEGIN CERTIFICATE-----\r\n" + Convert.ToBase64String(Abc) + "\r\n-----END CERTIFICATE-----\r\n";
            Assert.Equal(Abc, Huella.DerDePem(pem));
            Assert.Throws<ErrorFormato>(() => Huella.DerDePem(pem + pem));
            Assert.Throws<ErrorFormato>(() => Huella.DerDePem("sin certificado"));
            Assert.Throws<ErrorFormato>(() => Huella.DerDePem("-----BEGIN CERTIFICATE-----\n!!!\n-----END CERTIFICATE-----"));
        }

        [Fact]
        public void LeeLaRespuestaDelProtocolo()
        {
            string respuesta = "{\"tableNames\":[\"" + Convert.ToBase64String(Abc) + "\",\"" + Convert.ToBase64String(new byte[] { 1, 2 }) + "\"]}";
            Assert.True(Huella.CoincideCdp(respuesta, Huella.DesdeTexto(HuellaAbc)));
            Assert.False(Huella.CoincideCdp("{\"tableNames\":[]}", Huella.DesdeTexto(HuellaAbc)));
            Assert.False(Huella.CoincideCdp("{}", Huella.DesdeTexto(HuellaAbc)));
            Assert.False(Huella.CoincideCdp("no es json", Huella.DesdeTexto(HuellaAbc)));
            Assert.False(Huella.CoincideCdp("{\"tableNames\":[\"" + Convert.ToBase64String(new byte[] { 9 }) + "\"]}", Huella.DesdeTexto(HuellaAbc)));
        }

        [Fact]
        public void LeeElEstadoDeSeguridad()
        {
            string evento = "{\"visibleSecurityState\":{\"securityState\":\"insecure\",\"certificateSecurityState\":{\"protocol\":\"TLS 1.3\",\"certificate\":[\"" + Convert.ToBase64String(Abc) + "\"]}}}";
            Assert.True(Huella.CoincideEstadoSeguridad(evento, Huella.DesdeTexto(HuellaAbc)));
            Assert.False(Huella.CoincideEstadoSeguridad(evento.Replace(Convert.ToBase64String(Abc), Convert.ToBase64String(new byte[] { 7 })), Huella.DesdeTexto(HuellaAbc)));
            Assert.False(Huella.CoincideEstadoSeguridad("{\"visibleSecurityState\":{\"securityState\":\"secure\"}}", Huella.DesdeTexto(HuellaAbc)));
            Assert.False(Huella.CoincideEstadoSeguridad("{\"visibleSecurityState\":{\"certificateSecurityState\":{\"certificate\":[\"!!\"]}}}", Huella.DesdeTexto(HuellaAbc)));
            Assert.False(Huella.CoincideEstadoSeguridad("x", Huella.DesdeTexto(HuellaAbc)));
        }
    }

    public class PruebasDirecciones
    {
        private static Conexion Con(string direccion, int puerto)
        {
            return Conexion.Crear(direccion, puerto, Huella.Sha256(new byte[] { 1 }));
        }

        [Theory]
        [InlineData("https://servidor/", true)]
        [InlineData("https://servidor:443/cobros/1/?a=b#x", true)]
        [InlineData("https://SERVIDOR/inicio/", true)]
        [InlineData("http://servidor/", false)]
        [InlineData("https://servidor:8443/", false)]
        [InlineData("https://otro/", false)]
        [InlineData("https://servidor.evil.com/", false)]
        [InlineData("https://evil.com/servidor", false)]
        [InlineData("https://usuario@servidor/", false)]
        [InlineData("file:///C:/Windows/", false)]
        [InlineData("about:blank", false)]
        [InlineData("data:text/html,hola", false)]
        [InlineData("javascript:alert(1)", false)]
        [InlineData("mailto:a@b.c", false)]
        [InlineData("/relativa", false)]
        [InlineData("", false)]
        [InlineData(null, false)]
        public void SoloLaDireccionConfigurada(string url, bool esperado)
        {
            Assert.Equal(esperado, Direcciones.Permitida(url, Con("servidor", 443)));
        }

        [Theory]
        [InlineData("https://servidor/facturas/abrir/", true, "https://programa.example/inicio", true)]
        [InlineData("https://servidor/facturas/abrir/", false, "https://programa.example/inicio", false)]
        [InlineData("https://servidor/facturas/abrir/?siguiente=x", true, "https://programa.example/", false)]
        [InlineData("https://servidor/facturas/abrir", true, "https://programa.example/", false)]
        [InlineData("https://servidor/facturas/", true, "https://programa.example/", false)]
        [InlineData("https://otro/facturas/abrir/", true, "https://programa.example/", false)]
        [InlineData("https://servidor/facturas/abrir/", true, "http://programa.example/", false)]
        [InlineData("https://servidor/facturas/abrir/", true, "https://usuario:clave@programa.example/", false)]
        [InlineData("https://servidor/facturas/abrir/", true, "file:///C:/Windows/", false)]
        [InlineData("https://servidor/facturas/abrir/", true, "javascript:alert(1)", false)]
        [InlineData("https://servidor/facturas/abrir/", true, "https://servidor/inicio/", false)]
        [InlineData("https://servidor/facturas/abrir/", true, "", false)]
        [InlineData("https://servidor/Facturas/Abrir/", true, "https://programa.example/", false)]
        [InlineData("https://servidor/FACTURAS/ABRIR/", true, "https://programa.example/", false)]
        [InlineData("https://programa.example/inicio", true, "https://otro.example/", false)]
        [InlineData("https://programa.example/", true, "https://servidor/facturas/abrir/", false)]
        [InlineData(null, true, "https://programa.example/", false)]
        public void SoloLaSalidaRedirigidaDeAbrirFacturas(string origen, bool redirigida, string destino, bool esperado)
        {
            Assert.Equal(esperado, Direcciones.SalidaDeFacturas(origen, redirigida, destino, Con("servidor", 443)) != null);
        }

        [Fact]
        public void RespetaElPuertoYLaIp()
        {
            var conexion = Con("192.168.0.10", 8443);
            Assert.True(Direcciones.Permitida("https://192.168.0.10:8443/", conexion));
            Assert.False(Direcciones.Permitida("https://192.168.0.10/", conexion));
            Assert.False(Direcciones.Permitida("https://192.168.0.11:8443/", conexion));
        }

        [Theory]
        [InlineData("localhost", "localhost")]
        [InlineData("Caja-1", "caja-1")]
        [InlineData("servidor.local", "servidor.local")]
        [InlineData("10.0.0.1", "10.0.0.1")]
        [InlineData("1234", null)]
        [InlineData("a..b", null)]
        [InlineData("host.123", null)]
        public void NormalizaDirecciones(string entrada, string esperada)
        {
            Assert.Equal(esperada, Direcciones.Normalizar(entrada));
        }
    }

    public class PruebasPuente
    {
        private static readonly Conexion Servidor = Conexion.Crear("servidor", 443, Huella.Sha256(new byte[] { 1 }));
        private const string Origen = "https://servidor/configuracion/";

        [Fact]
        public void AceptaElegirCarpeta()
        {
            var mensaje = Puente.Validar("{\"tipo\":\"elegir_carpeta\",\"id\":\"a1\"}", Origen, Servidor, true, true);
            Assert.NotNull(mensaje);
            Assert.Equal(TipoMensaje.ElegirCarpeta, mensaje.Tipo);
            Assert.Equal("a1", mensaje.Id);
        }

        [Fact]
        public void AceptaDarPermiso()
        {
            var mensaje = Puente.Validar("{\"tipo\":\"dar_permiso\",\"id\":\"b2\",\"ruta\":\"D:\\\\Cortes\\\\2026\"}", Origen, Servidor, true, true);
            Assert.NotNull(mensaje);
            Assert.Equal(TipoMensaje.DarPermiso, mensaje.Tipo);
            Assert.Equal("D:\\Cortes\\2026", mensaje.Ruta);
        }

        [Theory]
        [InlineData("{\"tipo\":\"elegir_carpeta\",\"id\":\"a1\"}", "https://otro/", true, true)]
        [InlineData("{\"tipo\":\"elegir_carpeta\",\"id\":\"a1\"}", "http://servidor/", true, true)]
        [InlineData("{\"tipo\":\"elegir_carpeta\",\"id\":\"a1\"}", "https://servidor:8443/", true, true)]
        [InlineData("{\"tipo\":\"elegir_carpeta\",\"id\":\"a1\"}", Origen, false, true)]
        [InlineData("{\"tipo\":\"elegir_carpeta\",\"id\":\"a1\"}", Origen, true, false)]
        [InlineData("{\"tipo\":\"elegir_carpeta\",\"id\":\"a1\",\"extra\":\"x\"}", Origen, true, true)]
        [InlineData("{\"tipo\":\"ejecutar\",\"id\":\"a1\"}", Origen, true, true)]
        [InlineData("{\"tipo\":\"elegir_carpeta\",\"id\":\"a-1\"}", Origen, true, true)]
        [InlineData("{\"tipo\":\"elegir_carpeta\",\"id\":\"\"}", Origen, true, true)]
        [InlineData("{\"tipo\":\"elegir_carpeta\"}", Origen, true, true)]
        [InlineData("{\"tipo\":\"elegir_carpeta\",\"id\":1}", Origen, true, true)]
        [InlineData("\"elegir_carpeta\"", Origen, true, true)]
        [InlineData("{\"tipo\":\"dar_permiso\",\"id\":\"a1\"}", Origen, true, true)]
        [InlineData("{\"tipo\":\"dar_permiso\",\"id\":\"a1\",\"ruta\":\"C:\\\\\"}", Origen, true, true)]
        [InlineData("{\"tipo\":\"dar_permiso\",\"id\":\"a1\",\"ruta\":\"\\\\\\\\servidor\\\\c$\"}", Origen, true, true)]
        [InlineData("{\"tipo\":\"dar_permiso\",\"id\":\"a1\",\"ruta\":\"C:\\\\a\\\\..\\\\Windows\"}", Origen, true, true)]
        [InlineData("{\"tipo\":\"dar_permiso\",\"id\":\"a1\",\"ruta\":\"C:\\\\a\\\" -x \\\"b\"}", Origen, true, true)]
        [InlineData("{\"tipo\":\"dar_permiso\",\"id\":\"a1\",\"ruta\":\"C:\\\\a\",\"ruta2\":\"x\"}", Origen, true, true)]
        [InlineData(null, Origen, true, true)]
        public void DescartaLoDemas(string json, string origen, bool principal, bool verificado)
        {
            Assert.Null(Puente.Validar(json, origen, Servidor, principal, verificado));
        }

        [Fact]
        public void DescartaMensajesLargos()
        {
            string json = "{\"tipo\":\"elegir_carpeta\",\"id\":\"a1\"" + new string(' ', Puente.LargoMaximo) + "}";
            Assert.Null(Puente.Validar(json, Origen, Servidor, true, true));
        }

        [Fact]
        public void LasRespuestasSoloLlevanLaRuta()
        {
            Assert.Equal("{\"id\":\"a1\",\"ruta\":\"C:\\\\Datos\"}", Puente.RespuestaCarpeta("a1", "C:\\Datos"));
            Assert.Equal("{\"id\":\"a1\",\"ruta\":\"\"}", Puente.RespuestaCarpeta("a1", null));
            Assert.Equal("{\"id\":\"a1\",\"ruta\":\"C:\\\\\\u003cx\\u003e\"}", Puente.RespuestaCarpeta("a1", "C:\\<x>"));
            Assert.Equal("{\"id\":\"a1\"}", Puente.RespuestaPermiso("a1"));
        }
    }

    public class PruebasWhatsapp
    {
        private static readonly Conexion Servidor = Conexion.Crear("servidor", 443, Huella.Sha256(new byte[] { 1 }));
        private const string Origen = "https://servidor/mensajes/";
        private const string Aplicacion = "whatsapp://send?phone=5215512345678&text=Hola%20mar%C3%ADa";
        private const string Navegador = "https://web.whatsapp.com/send?phone=5215512345678&text=Hola";
        private static readonly byte[] Png = { 0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A, 0, 0, 0, 0 };
        private static readonly byte[] Jpeg = { 0xFF, 0xD8, 0xFF, 0xE0, 0, 0 };

        private static string Abrir(string url)
        {
            return "{\"tipo\":\"abrir_whatsapp\",\"id\":\"a1\",\"url\":" + Json.Texto(url) + "}";
        }

        private static string Copiar(string datos)
        {
            return "{\"tipo\":\"copiar_imagen\",\"id\":\"a1\",\"datos\":\"" + datos + "\"}";
        }

        [Theory]
        [InlineData(Aplicacion)]
        [InlineData(Navegador)]
        [InlineData("whatsapp://send?phone=12345678&text=")]
        public void AceptaLosEnlacesDeWhatsapp(string url)
        {
            var mensaje = Puente.Validar(Abrir(url), Origen, Servidor, true, true);
            Assert.NotNull(mensaje);
            Assert.Equal(TipoMensaje.AbrirWhatsapp, mensaje.Tipo);
            Assert.Equal(url, mensaje.Direccion);
        }

        [Theory]
        [InlineData("https://wa.me.evil.com/5215512345678?text=Hola")]
        [InlineData("https://wa.me/5215512345678?text=Hola")]
        [InlineData("https://web.whatsapp.com.evil.com/send?phone=5215512345678&text=Hola")]
        [InlineData("https://user@web.whatsapp.com/send?phone=5215512345678&text=Hola")]
        [InlineData("https://web.whatsapp.com:8443/send?phone=5215512345678&text=Hola")]
        [InlineData("http://web.whatsapp.com/send?phone=5215512345678&text=Hola")]
        [InlineData("whatsapp://call?phone=5215512345678&text=Hola")]
        [InlineData("whatsapp://send?phone=5215512345678&text=Hola&extra=1")]
        [InlineData("whatsapp://send?phone=5215512345678&text=Hola mundo")]
        [InlineData("whatsapp://send?phone=5215512345678&text=Hola\n")]
        [InlineData("whatsapp://send?phone=+5215512345678&text=Hola")]
        [InlineData("whatsapp://send?phone=1234567&text=Hola")]
        [InlineData("whatsapp://send?phone=1234567890123456&text=Hola")]
        [InlineData("whatsapp://send?text=Hola&phone=5215512345678")]
        [InlineData("javascript:alert(1)")]
        [InlineData("file:///C:/Windows/System32/calc.exe")]
        [InlineData("")]
        public void IgnoraCualquierOtroEnlace(string url)
        {
            Assert.Null(Puente.Validar(Abrir(url), Origen, Servidor, true, true));
        }

        [Fact]
        public void IgnoraUnTextoDemasiadoLargoOCaracteresFueraDelConjunto()
        {
            Assert.Null(Puente.Validar(Abrir("whatsapp://send?phone=5215512345678&text=" + new string('a', 4001)), Origen, Servidor, true, true));
            Assert.NotNull(Puente.Validar(Abrir("whatsapp://send?phone=5215512345678&text=" + new string('a', 4000)), Origen, Servidor, true, true));
            Assert.Null(Puente.Validar(Abrir("whatsapp://send?phone=5215512345678&text=\u00e1"), Origen, Servidor, true, true));
            Assert.Null(Puente.Validar(Abrir("whatsapp://send?phone=5215512345678&text=a#b"), Origen, Servidor, true, true));
        }

        [Fact]
        public void IgnoraEnlacesDeUnDocumentoNoVerificadoOUnOrigenAjeno()
        {
            Assert.Null(Puente.Validar(Abrir(Aplicacion), Origen, Servidor, true, false));
            Assert.Null(Puente.Validar(Abrir(Aplicacion), Origen, Servidor, false, true));
            Assert.Null(Puente.Validar(Abrir(Aplicacion), "https://otro/mensajes/", Servidor, true, true));
        }

        [Fact]
        public void AceptaUnaImagenPngOJpeg()
        {
            var png = Puente.Validar(Copiar(Convert.ToBase64String(Png)), Origen, Servidor, true, true);
            Assert.NotNull(png);
            Assert.Equal(TipoMensaje.CopiarImagen, png.Tipo);
            Assert.Equal(Png, png.Imagen);
            Assert.NotNull(Puente.Validar(Copiar(Convert.ToBase64String(Jpeg)), Origen, Servidor, true, true));
        }

        [Fact]
        public void IgnoraLoQueNoEsImagenOExcedeElLimite()
        {
            Assert.Null(Puente.Validar(Copiar(Convert.ToBase64String(new byte[] { 0x25, 0x50, 0x44, 0x46, 0x2D, 0x31 })), Origen, Servidor, true, true));
            Assert.Null(Puente.Validar(Copiar(Convert.ToBase64String(Encoding.UTF8.GetBytes("<svg></svg>"))), Origen, Servidor, true, true));
            Assert.Null(Puente.Validar(Copiar("no es base64!"), Origen, Servidor, true, true));
            Assert.Null(Puente.Validar(Copiar(""), Origen, Servidor, true, true));
            var grande = new byte[Whatsapp.LimiteImagen + 1];
            Array.Copy(Png, grande, Png.Length);
            Assert.Null(Puente.Validar(Copiar(Convert.ToBase64String(grande)), Origen, Servidor, true, true));
            var limite = new byte[Whatsapp.LimiteImagen];
            Array.Copy(Png, limite, Png.Length);
            Assert.NotNull(Puente.Validar(Copiar(Convert.ToBase64String(limite)), Origen, Servidor, true, true));
        }

        [Fact]
        public void IgnoraImagenesDeUnDocumentoNoVerificadoOConCamposDeMas()
        {
            string datos = Convert.ToBase64String(Png);
            Assert.Null(Puente.Validar(Copiar(datos), Origen, Servidor, true, false));
            Assert.Null(Puente.Validar(Copiar(datos), Origen, Servidor, false, true));
            Assert.Null(Puente.Validar("{\"tipo\":\"copiar_imagen\",\"id\":\"a1\",\"datos\":\"" + datos + "\",\"extra\":\"x\"}", Origen, Servidor, true, true));
        }

        [Fact]
        public void ElRechazoSoloSeContestaAlDocumentoVerificadoConUnIdValido()
        {
            string url = "whatsapp://call?phone=5215512345678&text=Hola";
            Assert.Equal("a1", Puente.IdParaRechazar(Abrir(url), Origen, Servidor, true, true));
            Assert.Equal("a1", Puente.IdParaRechazar(Copiar("no es base64!"), Origen, Servidor, true, true));
            Assert.Null(Puente.IdParaRechazar(Abrir(url), Origen, Servidor, true, false));
            Assert.Null(Puente.IdParaRechazar(Abrir(url), Origen, Servidor, false, true));
            Assert.Null(Puente.IdParaRechazar(Abrir(url), "https://otro/mensajes/", Servidor, true, true));
            Assert.Null(Puente.IdParaRechazar("{\"tipo\":\"abrir_whatsapp\",\"id\":\"a-1\"}", Origen, Servidor, true, true));
            Assert.Null(Puente.IdParaRechazar("no es json", Origen, Servidor, true, true));
            Assert.Null(Puente.IdParaRechazar(null, Origen, Servidor, true, true));
        }

        [Fact]
        public void LaRespuestaDeRechazoLlevaElIdYElMotivo()
        {
            Assert.Equal("{\"id\":\"a1\",\"ok\":false,\"motivo\":\"No\"}", Puente.RespuestaRechazo("a1", "No"));
        }

        [Fact]
        public void LaRespuestaSoloDiceSiSePudo()
        {
            Assert.Equal("{\"id\":\"a1\",\"ok\":true}", Puente.RespuestaResultado("a1", true));
            Assert.Equal("{\"id\":\"a1\",\"ok\":false}", Puente.RespuestaResultado("a1", false));
        }
    }

    public class PruebasRutas
    {
        [Theory]
        [InlineData("C:\\Cortes")]
        [InlineData("d:\\Respaldos\\Ariasmos 2026")]
        [InlineData("E:\\Banco\\Descargas\\Estados de cuenta")]
        [InlineData("C:\\Users\\Caja\\OneDrive\\Cortes")]
        public void AceptaCarpetasLocales(string ruta)
        {
            Assert.True(Rutas.EsCarpetaLocal(ruta));
        }

        [Theory]
        [InlineData("C:\\")]
        [InlineData("C:")]
        [InlineData("C:Cortes")]
        [InlineData("\\\\servidor\\compartida")]
        [InlineData("\\\\?\\C:\\Cortes")]
        [InlineData("\\\\.\\PhysicalDrive0")]
        [InlineData("C:\\Cortes\\")]
        [InlineData("C:\\Cortes\\\\Otro")]
        [InlineData("C:\\Cortes\\..\\Windows")]
        [InlineData("C:\\Cortes\\.")]
        [InlineData("C:\\Cortes\\a\"b")]
        [InlineData("C:\\Cortes\\a|b")]
        [InlineData("C:\\Cortes\\a*")]
        [InlineData("C:\\Cortes\\a?")]
        [InlineData("C:\\Cortes\\a:flujo")]
        [InlineData("C:\\Cortes/otra")]
        [InlineData("C:\\PROGRA~1\\Ariasmos")]
        [InlineData("C:\\Cortes\\CON")]
        [InlineData("C:\\Cortes\\nul.txt")]
        [InlineData("C:\\Cortes\\COM1")]
        [InlineData("C:\\Cortes\\punto.")]
        [InlineData("C:\\Cortes\\espacio ")]
        [InlineData("C:\\Cortes\\\tTab")]
        [InlineData("1:\\Cortes")]
        [InlineData("")]
        [InlineData(null)]
        public void RechazaRutasPeligrosas(string ruta)
        {
            Assert.False(Rutas.EsCarpetaLocal(ruta));
        }

        [Fact]
        public void RechazaRutasLargas()
        {
            Assert.False(Rutas.EsCarpetaLocal("C:\\" + new string('a', Rutas.LargoMaximo)));
        }
    }

    public class PruebasVentana
    {
        [Fact]
        public void LeeYEscribeElEstado()
        {
            var estado = EstadoVentana.Leer("10,-20,1280,800,1");
            Assert.NotNull(estado);
            Assert.Equal(-20, estado.Y);
            Assert.True(estado.Maximizada);
            Assert.Equal("10,-20,1280,800,1", estado.Escribir());
        }

        [Theory]
        [InlineData("")]
        [InlineData("1,2,3")]
        [InlineData("0,0,100,100,0")]
        [InlineData("0,0,1280,800,2")]
        [InlineData("0,0,99999,800,0")]
        [InlineData("a,0,1280,800,0")]
        public void RechazaEstadosRaros(string texto)
        {
            Assert.Null(EstadoVentana.Leer(texto));
        }

        [Fact]
        public void ElAgenteLlevaLaVersion()
        {
            Assert.Equal("Ariasmos/0.9.0 principal", Agente.Sufijo("0.9.0", true));
            Assert.Equal("Ariasmos/0.9.0 adicional", Agente.Sufijo("0.9.0", false));
            Assert.True(Agente.VersionValida("0.9.0"));
            Assert.False(Agente.VersionValida("0.9"));
        }
    }

    public class PruebasJson
    {
        [Fact]
        public void EscapaTextos()
        {
            Assert.Equal("\"a\\\"b\\\\c\\n\\u0001\"", Json.Texto("a\"b\\c\n\u0001"));
        }

        [Theory]
        [InlineData("{\"a\":1,}")]
        [InlineData("{\"a\":01}")]
        [InlineData("{\"a\":\"\\x\"}")]
        [InlineData("{\"a\":\"\u0001\"}")]
        [InlineData("{a:1}")]
        [InlineData("{\"a\":1}{")]
        [InlineData("{\"a\":tru}")]
        public void RechazaJsonInvalido(string texto)
        {
            Assert.Throws<ErrorFormato>(() => Json.Analizar(texto));
        }

        [Fact]
        public void RechazaDemasiadosNiveles()
        {
            Assert.Throws<ErrorFormato>(() => Json.Analizar(new string('[', 40) + new string(']', 40)));
        }
    }
}
