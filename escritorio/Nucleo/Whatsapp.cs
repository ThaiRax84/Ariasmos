using System;
using System.Text.RegularExpressions;

namespace Ariasmos.Nucleo
{
    public static class Whatsapp
    {
        public const int LimiteImagen = 4 * 1024 * 1024;
        public const int LargoMaximoEnlace = 4200;
        public const int LargoMaximoDatos = (LimiteImagen + 2) / 3 * 4;

        private static readonly byte[] FirmaPng = { 0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A };
        private static readonly byte[] FirmaJpeg = { 0xFF, 0xD8, 0xFF };
        private static readonly Regex Aplicacion = new Regex(@"^whatsapp://send\?phone=[0-9]{8,15}&text=[A-Za-z0-9%._~-]{0,4000}\z", RegexOptions.CultureInvariant);
        private static readonly Regex Navegador = new Regex(@"^https://web\.whatsapp\.com/send\?phone=[0-9]{8,15}&text=[A-Za-z0-9%._~-]{0,4000}\z", RegexOptions.CultureInvariant);

        public static bool EnlaceValido(string direccion)
        {
            return direccion != null
                && direccion.Length <= LargoMaximoEnlace
                && (Aplicacion.IsMatch(direccion) || Navegador.IsMatch(direccion));
        }

        public static byte[] DecodificarImagen(string datos)
        {
            if (string.IsNullOrEmpty(datos) || datos.Length > LargoMaximoDatos)
            {
                return null;
            }
            byte[] bytes;
            try
            {
                bytes = Convert.FromBase64String(datos);
            }
            catch (FormatException)
            {
                return null;
            }
            if (bytes.Length == 0 || bytes.Length > LimiteImagen)
            {
                return null;
            }
            return Empieza(bytes, FirmaPng) || Empieza(bytes, FirmaJpeg) ? bytes : null;
        }

        private static bool Empieza(byte[] bytes, byte[] firma)
        {
            if (bytes.Length < firma.Length)
            {
                return false;
            }
            for (int i = 0; i < firma.Length; i++)
            {
                if (bytes[i] != firma[i])
                {
                    return false;
                }
            }
            return true;
        }
    }
}
