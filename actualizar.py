# -*- coding: utf-8 -*-
"""Actualiza la cartelera de los teatros de Córdoba.

Lee la venta de convenios (Janto) para fechas, precios y entradas libres, y la
web oficial (teatrocordoba.es) solo para las obras que aún no tienen ficha.

Genera:
  index.html              la página (la que sirve GitHub Pages)
  datos/novedades.json    qué ha cambiado en esta ejecución
  datos/pendientes.json   obras nuevas sin ficha redactada

Las fichas (argumento, reparto, género...) están en datos/fichas.json y se
editan a mano. Solo usa la biblioteca estándar de Python.

Uso:  python actualizar.py             solo regenera index.html
      python actualizar.py --publicar  además sube los cambios a GitHub
      python actualizar.py --aviso-prueba  manda un aviso de prueba por correo (vía GitHub)
"""
import datetime
import html
import http.cookiejar
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
import urllib.parse
import urllib.request

AQUI = os.path.dirname(os.path.abspath(__file__))
JANTO = 'https://conveniosteatrocordoba.janto.es'
PORTADA = JANTO + '/janto/main.php'
GATEWAY = JANTO + '/repositorios/repo43r12/public/cgi/Gateway.php'
OFICIAL = 'https://teatrocordoba.es'
WEB = 'https://mgmorente.github.io/cartelera-cordoba/'
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) cartelera-personal'
DIAS_NUEVO = 14          # días que una obra recién aparecida luce la etiqueta «Nuevo»
ID_NO_ES_OBRA = {'4034'}  # «Consulte sus entradas»

SALA = {'GTG': ('Teatro Góngora', 'C/ Jesús y María, 10'), 'GTC': ('Gran Teatro', 'Avda. del Gran Capitán, 3')}
CICLO = {'NAVIDAD': 'Navidad', 'TEATRO': '', 'TEATRO CLÁSICO': 'Teatro clásico', 'CICLO MUJER': 'Ciclo Mujer',
         'CICLO VAMOS AL TEATRO': 'Vamos al teatro', 'CICLO ANDALUCES DE AHORA': 'Andaluces de ahora',
         'LÍRICA-ÓPERA': 'Lírica-Ópera'}
GENERO_POR_CICLO = {'CICLO VAMOS AL TEATRO': ['Familiar'], 'LÍRICA-ÓPERA': ['Lírica y zarzuela']}
DTO = {'AYUNTAMIENTO DTO': 'Ayuntamiento', 'EMACSA DTO': 'Emacsa', 'GMU DTO': 'GMU', 'IMDEEC DTO': 'Imdeec',
       'MERCACORDOBA DTO': 'Mercacórdoba', 'SADECO DTO': 'Sadeco', '30% SATSE': 'SATSE',
       '1 COLECTIVOS CON DESCUENTO': 'Colectivos', 'BONOARTES ESCENICAS DTO': 'Bono Artes Escénicas'}

opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def ruta(*p):
    return os.path.join(AQUI, *p)


def lee_json(nombre, defecto):
    try:
        with open(ruta('datos', nombre), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


def guarda_json(nombre, dato):
    os.makedirs(ruta('datos'), exist_ok=True)
    with open(ruta('datos', nombre), 'w', encoding='utf-8') as f:
        json.dump(dato, f, ensure_ascii=False, indent=1)


def pide(url, datos=None, referer=None):
    cab = {'User-Agent': UA}
    if referer:
        cab['Referer'] = referer
    cuerpo = urllib.parse.urlencode(datos).encode() if datos else None
    ultimo = None
    for intento in range(3):
        try:
            with opener.open(urllib.request.Request(url, cuerpo, cab), timeout=40) as r:
                return r.read().decode('utf-8', 'replace')
        except Exception as e:  # red caída, 5xx...
            ultimo = e
            time.sleep(2 + 3 * intento)
    raise RuntimeError('No se pudo leer %s: %s' % (url, ultimo))


def entero(v):
    try:
        v = int(v)
    except (TypeError, ValueError):
        return None
    return v if v >= 0 else None


def limpio(s):
    return re.sub(r'\s+', ' ', html.unescape(s or '')).strip()


# ---------------------------------------------------------------- Janto

class Janto:
    def __init__(self):
        portada = pide(PORTADA)
        self.sesion = re.search(r'USER_ID_SESSION = "([0-9.]+)', portada).group(1)
        self.marca = re.search(r'TIMESTAMP_NAVEGACION = "([0-9]+)', portada).group(1)

    def consulta(self, nivel, opcional=False, **extra):
        p = {'Idioma': '01', 'idIdioma': 'ES', 'Nivel': nivel, 'IdTerminalWeb': '1015', 'seccion': '1a',
             'instala': '_UNI', 'timeStamp': self.marca, 'UserSession': self.sesion}
        p.update(extra)
        texto = pide(GATEWAY, p, referer=PORTADA)
        time.sleep(0.25)
        if '##JSON##' not in texto:
            if opcional:
                return {}
            raise RuntimeError('Respuesta inesperada de la venta de convenios (%s): %s' % (nivel, texto[:120]))
        return json.loads(texto.split('##JSON##')[1])[0]


def lee_janto():
    """Devuelve {id: {nombre, rec, tipo, sesiones:[...]}} con todo lo que hay a la venta."""
    j = Janto()
    j.consulta('Constantes', opcional=True)
    ini = j.consulta('Inicio')
    tipos = {limpio(k): v['Id'] for k, v in (ini.get('TipoE') or {}).items()}
    obras = {}
    for nombre, ev in (ini.get('Evento') or {}).items():
        ear = ev['EAR']
        for _, recintos in (ear.items() if isinstance(ear, dict) else enumerate(ear)):
            for rec, eventos in recintos.items():
                for eid, e in eventos.items():
                    if eid in ID_NO_ES_OBRA:
                        continue
                    tipo = limpio(e.get('TipoE', ''))
                    r = j.consulta('Sesiones', idRecinto=rec, idEvento=eid, IDsRecinto='0;' + rec,
                                   IDSEvento='0;' + eid, conexiones='0', idTipoE=tipos.get(tipo, ''),
                                   infoAdEvento=e.get('IdInfo', ''))
                    escolar = eid.endswith('C')
                    base = eid.rstrip('C')
                    o = obras.setdefault(base, {'nombre': limpio(nombre), 'rec': rec, 'tipo': tipo,
                                                'desc': [limpio(e.get('Desc1')), limpio(e.get('Desc2'))],
                                                'sesiones': []})
                    if not escolar:
                        o.update(nombre=limpio(nombre), rec=rec, tipo=tipo)
                    for s in r.get('Sesion') or []:
                        o['sesiones'].append(lee_sesion(j, rec, eid, tipos.get(tipo, ''), s, escolar))
    return obras


def lee_sesion(j, rec, eid, tipo_id, s, escolar):
    f = s['HoraSes']
    iso = '%s-%s-%sT%s:%s:00' % (f[:4], f[4:6], f[6:8], f[8:10], f[10:12])
    if escolar:
        return {'fecha': iso, 'escolar': True, 'min': 0, 'max': 0, 'disp': 0, 'total': 0, 'zonas': [], 'dtos': []}
    d = j.consulta('Detalle_1_Aforo', idRecinto=rec, idEvento=eid, idSesion=s['IdSesion'], conexiones='0',
                   idTipoE=tipo_id, NivelPrecios='3', IdVentaCombinada='')
    zs = (d.get('Aforo') or {}).get('Zona') or []
    if not zs:
        return {'fecha': iso, 'min': None, 'max': None, 'disp': 0, 'total': entero(s.get('AforoMax')) or 0,
                'zonas': [], 'dtos': [], 'pctConv': 0}
    z = zs[0]
    bl = z.get('Bloque') or []
    if len(bl) > 1:
        zonas = [{'n': limpio(b.get('DescBloque')), 'min': entero(b.get('MinPrecio')), 'max': entero(b.get('MaxPrecio')),
                  'disp': entero(b.get('Disponible')) or 0} for b in bl]
    else:
        zonas = [{'n': 'Entresuelo / butaca' if z.get('MinPrecio') != z.get('MaxPrecio') else 'Localidades',
                  'min': entero(z.get('MinPrecio')), 'max': entero(z.get('MaxPrecio')),
                  'disp': entero(z.get('Disponible')) or 0}]
    dt = {}
    for c in ((d.get('Etiquetas') or {}).get('Pago') or {}).get('Comisiones') or []:
        k = limpio(c.get('Desc'))
        if k in DTO and c.get('Signo') == '-' and c.get('TipoComision') == 'P':
            dt[DTO[k]] = int(c['Valor']) // 100
    conv = [v for k, v in dt.items() if k != 'Bono Artes Escénicas']
    return {'fecha': iso, 'min': entero(z.get('MinPrecio')), 'max': entero(z.get('MaxPrecio')),
            'minConv': entero(z.get('MinPrecioComision')), 'disp': entero(z.get('Disponible')) or 0,
            'total': entero(z.get('AforoTotal')) or 0, 'zonas': zonas,
            'dtos': [{'n': k, 'pct': v} for k, v in sorted(dt.items(), key=lambda kv: (-kv[1], kv[0]))],
            'pctConv': max(conv) if conv else 0}


# ---------------------------------------------------------------- web oficial (solo obras sin ficha)

def sin_tildes(s):
    s = unicodedata.normalize('NFD', s.lower())
    return re.sub(r'[^a-z0-9 ]+', ' ', ''.join(c for c in s if unicodedata.category(c) != 'Mn'))


def busca_oficial(eid, nombre):
    """Busca la ficha oficial de una obra nueva. Devuelve datos básicos o {}."""
    try:
        urls = []
        for mapa in ('/ajde_events-sitemap.xml', '/ajde_events-sitemap2.xml'):
            x = pide(OFICIAL + mapa)
            urls += re.findall(r'<loc>([^<]+)</loc>\s*<lastmod>([^<]+)', x)
        limite = (datetime.date.today() - datetime.timedelta(days=300)).isoformat()
        palabras = [w for w in sin_tildes(nombre).split() if len(w) > 2]
        cand = []
        for u, mod in urls:
            if mod[:10] < limite:
                continue
            slug = u.rstrip('/').rsplit('/', 1)[-1].replace('-', ' ')
            n = sum(1 for w in palabras if w in slug.split())
            if n:
                cand.append((n, mod, u))
        for _, _, u in sorted(cand, reverse=True)[:6]:
            t = pide(u)
            if not re.search(r'entradas\.teatrocordoba\.es/[^"\']*/%s["\'/?]' % re.escape(eid), t):
                continue
            return lee_oficial(u, t)
    except Exception as e:
        print('  aviso: no pude leer la web oficial para «%s»: %s' % (nombre, e))
    return {}


def lee_oficial(url, t):
    og = dict(re.findall(r'<meta property="og:(\w+)" content="([^"]*)"', t))
    b = t[t.find('<body'):]
    b = re.sub(r'<script.*?</script>|<style.*?</style>|<nav.*?</nav>', '', b, flags=re.S)
    enl = re.findall(r'<a[^>]+href="([^"]+)"[^>]*>\s*(?:<[^>]+>\s*)*(Ver Dossier|Comprar Entradas|COMPRAR ENTRADAS)', b)
    txt = html.unescape(re.sub(r'<[^>]+>', '\n', b))
    txt = re.sub(r'[ \t\xa0]+', ' ', txt)
    txt = re.sub(r'\s*\n\s*', '\n', txt)
    cab = txt[txt.find('Buscar:\n') + 8:].split('\n')
    cab = cab[:cab.index('Comprar Entradas')] if 'Comprar Entradas' in cab[:8] else cab[:1]
    m = re.search(r'\nCOMPRAR ENTRADAS\nInformación\n(.*?)\nCondiciones de Venta y Acceso\n', txt, re.S)
    d = re.search(r'Ficha técnica.*?Duración\s*(\d+)\s*min', re.sub(r'\s+', ' ', txt))
    sub = cab[1] if len(cab) >= 5 else ''
    return {'titulo_oficial': cab[0] if cab else '', 'sub': sub.title() if sub.isupper() else sub,
            'img': og.get('image', ''), 'urlOficial': url,
            'urlDossier': next((h for h, e in enl if 'Dossier' in e), ''),
            'urlCompra': next((h for h, e in enl if 'entradas.teatrocordoba.es' in h), ''),
            'precioOficial': cab[-1] if len(cab) >= 3 else '', 'duracion': int(d.group(1)) if d else None,
            'texto': m.group(1) if m else ''}


def titulo_bonito(s):
    s = s.strip()
    return s[:1].upper() + s[1:].lower() if s.isupper() else s


# ---------------------------------------------------------------- montaje

def monta(janto, fichas, estado, hoy):
    pendientes = lee_json('pendientes.json', {})
    obras, nuevas = [], []
    primera_vez = not estado.get('vistos')
    vistos = estado.setdefault('vistos', {})
    for eid, j in janto.items():
        if eid not in vistos:
            vistos[eid] = {'nombre': j['nombre'], 'desde': None if primera_vez else hoy}
            if not primera_vez:
                nuevas.append(eid)
        f = fichas.get(eid)
        if not f:
            p = pendientes.get(eid)
            if not p or not p.get('urlOficial'):
                p = busca_oficial(eid, j['nombre'])
                p['nombre'] = j['nombre']
                pendientes[eid] = p
            f = {'titulo': titulo_bonito(p.get('titulo_oficial') or j['nombre']),
                 'sub': p.get('sub') or ' · '.join(x for x in j['desc'] if x),
                 'generos': GENERO_POR_CICLO.get(j['tipo'], ['Sin clasificar']), 'publico': 'Sin clasificar', 'edad': '',
                 'autor': '', 'direccion': '', 'compania': '',
                 'resumen': 'Obra recién añadida a la venta: todavía no tiene resumen. Mira la ficha oficial para el argumento y el reparto.',
                 'reparto': [], 'equipo': [], 'duracion': p.get('duracion'), 'img': p.get('img', ''),
                 'urlOficial': p.get('urlOficial', ''), 'urlDossier': p.get('urlDossier', ''),
                 'urlCompra': p.get('urlCompra', ''), 'precioOficial': p.get('precioOficial', '')}
        else:
            pendientes.pop(eid, None)
        o = dict(f)
        desde = vistos[eid].get('desde')
        o.update(id=eid, sala=SALA.get(j['rec'], (j['rec'], ''))[0], direccionSala=SALA.get(j['rec'], ('', ''))[1],
                 ciclo=CICLO.get(j['tipo'], j['tipo'].capitalize()), sesiones=j['sesiones'],
                 urlConvenio='%s?Nivel=Evento&idEvento=%s&idRecinto=%s' % (PORTADA, eid, j['rec']),
                 nuevo=bool(desde) and (datetime.date.fromisoformat(hoy) - datetime.date.fromisoformat(desde)).days <= DIAS_NUEVO)
        gen = [s for s in j['sesiones'] if not s.get('escolar') and s.get('min') is not None]
        if not gen:
            continue
        nums = [int(v) * 100 for v in re.findall(r'(\d+)\s*(?:€|a\b)', o.get('precioOficial') or '')]
        if nums and (min(nums) != min(s['min'] for s in gen) or max(nums) != max(s['max'] for s in gen)):
            o['avisoPrecio'] = ('Ojo: la web oficial y el sistema de venta no coinciden en el precio de esta obra. '
                                'La tabla muestra el del sistema de venta, que es el que se cobra.')
        obras.append(o)
    guarda_json('pendientes.json', pendientes)
    return obras, nuevas, pendientes


def escribe(plantilla, destino, obras, generado):
    datos = json.dumps({'generado': generado, 'obras': obras}, ensure_ascii=False).replace('</', '<\\/')
    with open(ruta('plantillas', plantilla), encoding='utf-8') as f:
        pagina = f.read().replace('__DATOS__', datos)
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    with open(destino + '.tmp', 'w', encoding='utf-8') as f:
        f.write(pagina)
    os.replace(destino + '.tmp', destino)


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    ahora = datetime.datetime.now()
    if '--aviso-prueba' in sys.argv:
        escribe_aviso(ahora, 'Cartelera Córdoba: aviso de prueba', ['Así llegará el aviso cuando salga una obra nueva.'])
        return publica(ahora)
    hoy = ahora.date().isoformat()
    janto = lee_janto()
    if len(janto) < 3:
        print('ERROR: la venta de convenios devolvió %d obras; no toco la página.' % len(janto))
        return 2
    fichas = lee_json('fichas.json', {})
    estado = lee_json('estado.json', {})
    antes = estado.get('ultima', {})
    obras, nuevas, pendientes = monta(janto, fichas, estado, hoy)

    ahora_d = {o['id']: {'titulo': o['titulo'], 'disp': sum(s['disp'] for s in o['sesiones']),
                         'fechas': sorted(s['fecha'] for s in o['sesiones'])} for o in obras}
    nov = {'fecha': ahora.strftime('%Y-%m-%d %H:%M'), 'total': len(obras),
           'nuevas': [{'id': i, 'titulo': ahora_d[i]['titulo'], 'fechas': ahora_d[i]['fechas']} for i in nuevas if i in ahora_d],
           'retiradas': [v['titulo'] for i, v in antes.items() if i not in ahora_d],
           'agotadas': [v['titulo'] for i, v in ahora_d.items() if v['disp'] == 0 and antes.get(i, {}).get('disp', 1) > 0],
           'cambio_fechas': [v['titulo'] for i, v in ahora_d.items() if i in antes and antes[i].get('fechas') != v['fechas']],
           'sin_ficha': [{'id': i, 'nombre': p.get('nombre', ''), 'urlOficial': p.get('urlOficial', '')} for i, p in pendientes.items()]}
    estado['ultima'] = ahora_d
    guarda_json('estado.json', estado)
    guarda_json('novedades.json', nov)

    generado = ahora.strftime('%Y-%m-%dT%H:%M:%S')
    escribe('pagina.html', ruta('index.html'), obras, generado)

    print('Cartelera actualizada: %d espectáculos.' % len(obras))
    print('NUEVAS: %d' % len(nov['nuevas']))
    for n in nov['nuevas']:
        print('  + %s (%s)' % (n['titulo'], ', '.join(f[:16].replace('T', ' ') for f in n['fechas'])))
    for clave, texto in (('retiradas', 'Ya no están a la venta'), ('agotadas', 'Se han agotado'), ('cambio_fechas', 'Cambian de fechas')):
        if nov[clave]:
            print('%s: %s' % (texto, '; '.join(nov[clave])))
    if nov['sin_ficha']:
        print('SIN FICHA: %s' % '; '.join(p['nombre'] for p in nov['sin_ficha']))
    if nov['nuevas']:
        escribe_aviso(ahora, 'Cartelera Córdoba: %d obra%s nueva%s' % ((len(nov['nuevas']),) + (('', '') if len(nov['nuevas']) == 1 else ('s', 's'))),
                      ['- **%s** · %s' % (n['titulo'], ', '.join(f[:16].replace('T', ' ') for f in n['fechas'])) for n in nov['nuevas']])
    if '--publicar' in sys.argv:
        return publica(ahora)
    return 0


def escribe_aviso(ahora, titulo, lineas):
    """Deja un fichero en avisos/; al subirlo, GitHub abre una incidencia y avisa por correo."""
    os.makedirs(ruta('avisos'), exist_ok=True)
    with open(ruta('avisos', ahora.strftime('%Y-%m-%d-%H%M') + '.md'), 'w', encoding='utf-8', newline='
') as f:
        f.write('# %s

%s

Ver la cartelera: %s
' % (titulo, '
'.join(lineas), WEB))


def git(*args):
    return subprocess.run(['git', '-C', AQUI] + list(args), capture_output=True, text=True, encoding='utf-8', errors='replace')


def publica(ahora):
    git('add', '-A')
    if git('diff', '--cached', '--quiet').returncode == 0:
        print('Sin cambios que subir.')
        return 0
    git('commit', '-m', 'Actualiza cartelera %s' % ahora.strftime('%Y-%m-%d %H:%M'))
    r = git('push')
    if r.returncode != 0:
        print('ERROR al subir a GitHub: %s' % (r.stderr or r.stdout).strip()[-300:])
        return 3
    print('Subido a GitHub.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
