using System;
using System.Collections.Generic;

namespace Ariasmos.Nucleo
{
    public enum TipoMensaje
    {
        ElegirCarpeta,
        DarPermiso,
        AbrirWhatsapp,
        CopiarImagen,
    }

    public sealed class MensajePuente
    {
        public MensajePuente(TipoMensaje tipo, string id, string ruta)
        {
            Tipo = tipo;
            Id = id;
            Ruta = ruta;
        }

        public MensajePuente(TipoMensaje tipo, string id, string direccion, byte[] imagen)
        {
            Tipo = tipo;
            Id = id;
            Direccion = direccion;
            Imagen = imagen;
        }

        public TipoMensaje Tipo { get; private set; }

        public string Id { get; private set; }

        public string Ruta { get; private set; }

        public string Direccion { get; private set; }

        public byte[] Imagen { get; private set; }
    }

    public static class Puente
    {
        public const int LargoMaximo = 1024;
        public const int LargoMaximoEnlace = 4400;
        public const int LargoMaximoImagen = Whatsapp.LargoMaximoDatos + 200;

        private static Dictionary<string, object> Leer(string json, string origen, Conexion conexion, bool principal, bool documentoVerificado)
        {
            if (!principal || !documentoVerificado || conexion == null)
            {
                return null;
            }
            if (!Direcciones.Permitida(origen, conexion))
            {
                return null;
            }
            if (json == null || json.Length > LargoMaximoImagen)
            {
                return null;
            }
            try
            {
                return Json.ObjetoPlano(json);
            }
            catch (ErrorFormato)
            {
                return null;
            }
        }

        public static string IdParaRechazar(string json, string origen, Conexion conexion, bool principal, bool documentoVerificado)
        {
            var objeto = Leer(json, origen, conexion, principal, documentoVerificado);
            string id = objeto != null && objeto.ContainsKey("id") ? objeto["id"] as string : null;
            return IdValido(id) ? id : null;
        }

        public static MensajePuente Validar(string json, string origen, Conexion conexion, bool principal, bool documentoVerificado)
        {
            var objeto = Leer(json, origen, conexion, principal, documentoVerificado);
            if (objeto == null)
            {
                return null;
            }
            string tipo = objeto.ContainsKey("tipo") ? objeto["tipo"] as string : null;
            string id = objeto.ContainsKey("id") ? objeto["id"] as string : null;
            if (!IdValido(id))
            {
                return null;
            }
            if (tipo == "abrir_whatsapp" && objeto.Count == 3 && json.Length <= LargoMaximoEnlace)
            {
                string direccion = objeto.ContainsKey("url") ? objeto["url"] as string : null;
                return Whatsapp.EnlaceValido(direccion) ? new MensajePuente(TipoMensaje.AbrirWhatsapp, id, direccion, null) : null;
            }
            if (tipo == "copiar_imagen" && objeto.Count == 3)
            {
                byte[] imagen = Whatsapp.DecodificarImagen(objeto.ContainsKey("datos") ? objeto["datos"] as string : null);
                return imagen == null ? null : new MensajePuente(TipoMensaje.CopiarImagen, id, null, imagen);
            }
            if (json.Length > LargoMaximo)
            {
                return null;
            }
            if (tipo == "elegir_carpeta" && objeto.Count == 2)
            {
                return new MensajePuente(TipoMensaje.ElegirCarpeta, id, null);
            }
            if (tipo == "dar_permiso" && objeto.Count == 3 && objeto.ContainsKey("ruta"))
            {
                string ruta = objeto["ruta"] as string;
                if (!Rutas.EsCarpetaLocal(ruta))
                {
                    return null;
                }
                return new MensajePuente(TipoMensaje.DarPermiso, id, ruta);
            }
            return null;
        }

        public static bool IdValido(string id)
        {
            if (string.IsNullOrEmpty(id) || id.Length > 32)
            {
                return false;
            }
            foreach (char c in id)
            {
                bool valido = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9');
                if (!valido)
                {
                    return false;
                }
            }
            return true;
        }

        public static string RespuestaCarpeta(string id, string ruta)
        {
            return "{\"id\":" + Json.Texto(id) + ",\"ruta\":" + Json.Texto(ruta ?? string.Empty) + "}";
        }

        public static string RespuestaPermiso(string id)
        {
            return "{\"id\":" + Json.Texto(id) + "}";
        }

        public static string RespuestaResultado(string id, bool correcto)
        {
            return "{\"id\":" + Json.Texto(id) + ",\"ok\":" + (correcto ? "true" : "false") + "}";
        }

        public static string RespuestaRechazo(string id, string motivo)
        {
            return "{\"id\":" + Json.Texto(id) + ",\"ok\":false,\"motivo\":" + Json.Texto(motivo) + "}";
        }
    }
}
