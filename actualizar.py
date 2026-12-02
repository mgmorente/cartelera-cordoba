# -*- coding: utf-8 -*-
"""Actualiza la cartelera de los teatros de Córdoba.

Fuentes:
  - Gran Teatro y Teatro Góngora: venta de convenios (Janto) para fechas, precios
    y entradas libres; teatrocordoba.es solo para las obras que aún no tienen ficha.
  - Teatro Avanti: su web (teatroavanti.com) para fechas, horas y precios. No
    publica entradas libres.
  - Teatro de la Axerquía: la página de la sala en teatrocordoba.es. Sus
    espectáculos los venden promotores externos; tampoco hay entradas libres.

Genera:
  index.html              la página (la que sirve GitHub Pages)
  datos/novedades.json    qué ha cambiado en esta ejecución
  datos/pendientes.json   obras nuevas sin ficha redactada
  datos/avisos_pendientes.json   obras nuevas de las que aún no se ha avisado por correo

Las fichas (argumento, reparto, género...) están en datos/fichas.json y se
editan a mano. Solo usa la biblioteca estándar de Python.

Uso:  python actualizar.py             solo regenera index.html
      python actualizar.py --publicar  además sube los cambios a GitHub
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
AVANTI = 'https://www.teatroavanti.com'
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) cartelera-personal'
DIAS_NUEVO = 14          # días que una obra recién aparecida luce la etiqueta «Nuevo»
ID_NO_ES_OBRA = {'4034'}  # «Consulte sus entradas»
EXTERNAS = {'av': 'Teatro Avanti', 'ax': 'Teatro de la Axerquía'}  # prefijo de id -> fuente que no es Janto

SALA = {'GTG': ('Teatro Góngora', 'C/ Jesús y María, 10'), 'GTC': ('Gran Teatro', 'Avda. del Gran Capitán, 3'),
        'AVA': ('Teatro Avanti', 'C/ María Auxiliadora'),
        'AXE': ('Teatro de la Axerquía', 'Avda. Menéndez Pidal')}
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


# ---------------------------------------------------------------- Teatro Avanti

MINUSCULAS = {'a', 'al', 'con', 'de', 'del', 'el', 'en', 'la', 'las', 'los', 'para', 'por', 'que', 'un', 'una', 'y'}


def titulo_capitalizado(s):
    pal = s.strip().lower().split()
    return ' '.join(w if (i and w in MINUSCULAS) else w[:1].upper() + w[1:] for i, w in enumerate(pal))


def texto_plano(t):
    b = t[t.find('<body'):]
    b = re.sub(r'<script.*?</script>|<style.*?</style>', '', b, flags=re.S)
    x = html.unescape(re.sub(r'<[^>]+>', '\n', b))
    x = re.sub(r'[ \t\xa0]+', ' ', x)
    return re.sub(r'\s*\n\s*', '\n', x)


def lee_avanti():
    """Devuelve {'av<id>': {...}} con los eventos anunciados en la web del Teatro Avanti."""
    ids, pagina = [], 1
    while pagina <= 8:
        t = pide('%s/es/events/index?pastevents=false&page=%d' % (AVANTI, pagina))
        nuevos = [i for i in dict.fromkeys(re.findall(r'/events/view/(\d+)', t)) if i not in ids]
        if not nuevos:
            break
        ids += nuevos
        pagina += 1
        time.sleep(0.3)
    obras = {}
    for i in ids:
        try:
            o = lee_evento_avanti(i)
        except Exception as e:
            print('  aviso: no pude leer el evento %s del Avanti: %s' % (i, e))
            continue
        if o:
            obras['av' + i] = o
        time.sleep(0.3)
    return obras


def lee_evento_avanti(i):
    url = '%s/es/events/view/%s/evento' % (AVANTI, i)
    t = pide(url)
    x = texto_plano(t)
    m = re.search(r'<meta property="og:title" content="([^"]*)"', t)
    completo = limpio(m.group(1)) if m else ''
    z = x.find('Añadir al Calendario')
    cal = re.search(r'(\d\d)-(\d\d)-(\d{4}) (\d\d):(\d\d)', x[z:z + 200]) if z >= 0 else None
    if not completo or not cal:
        return None
    mes, dia, anio, hh, mm = cal.groups()
    # «TÍTULO - Artista - Viernes 15 Enero (20:30 h) Público Adulto»
    partes = [p.strip() for p in completo.split(' - ')]
    cola = partes[-1] if len(partes) > 1 and re.search(r'\d{1,2}:\d\d|P[úu]blico', partes[-1], re.I) else ''
    if cola:
        partes = partes[:-1]
    horas = re.findall(r'(\d{1,2}):(\d\d)', cola) or [(hh, mm)]
    if re.search(r'familiar|infantil', cola, re.I):
        publico = 'Familiar'
    else:
        publico = 'Adultos' if re.search(r'adulto', cola, re.I) else ('Todos los públicos' if re.search(r'todos', cola, re.I) else 'Sin clasificar')
    a = x.find('\nEventos\n/\n')
    cuerpo = x[a + 11:z] if a >= 0 else x[:z]
    cuerpo = cuerpo.split('* En caso de suspensi')[0]
    precios = []
    lineas = cuerpo.split('\n')
    for n, l in enumerate(lineas):
        pm = re.fullmatch(r'(.*?)(\d+(?:[.,]\d+)?) ?€', l.strip())
        if not pm:
            continue
        etq = pm.group(1).strip(' :') or (lineas[n - 1].strip(' :') if n else '')
        if len(etq) > 40 or re.search(r'DTO|%', etq):
            continue
        precios.append((etq or 'Entrada', int(round(float(pm.group(2).replace(',', '.')) * 100))))
    zonas = [{'n': e[:1].upper() + e[1:], 'min': c, 'max': c, 'disp': None} for e, c in precios]
    cents = [c for _, c in precios]
    ses = [{'fecha': '%s-%s-%sT%02d:%s:00' % (anio, mes, dia, int(h), mi), 'min': min(cents) if cents else None,
            'max': max(cents) if cents else None, 'disp': None, 'total': None, 'zonas': zonas, 'dtos': [], 'pctConv': 0}
           for h, mi in dict.fromkeys(horas)]
    dur = re.search(r"(?<!\d)(\d{2,3}) ?(?:min|')", cuerpo, re.I)
    clave = [w for w in sin_tildes(' '.join(partes)).split() if len(w) > 3]
    # enlaces de compra: el teatro a veces deja el de otro evento, así que en los de
    # Entradium se exige que la dirección contenga una palabra del título
    compra = [h for h in dict.fromkeys(re.findall(r'href="(https?://[^"]+)"[^>]*>(?:\s|<[^>]+>|&\w+;)*[^<]{0,12}COMPRAR', t, re.I))
              if 'entradium.com' not in h or not clave or any(w in h.lower() for w in clave)]
    desc = cuerpo.split('€')[-1] if '€' in cuerpo else cuerpo
    tx = sin_tildes(cuerpo)
    generos = ['Familiar'] if publico == 'Familiar' else []
    if re.search(r'monologo|comic|humor|comedia|chiste|risa', tx):
        generos.append('Comedia')
    if re.search(r'musical|concierto|cancion', tx) and 'Comedia' not in generos:
        generos.append('Música')
    return {'nombre': completo, 'rec': 'AVA', 'tipo': '', 'desc': [], 'sesiones': ses,
            'auto': {'titulo': titulo_capitalizado(partes[0]), 'sub': ' · '.join(partes[1:]),
                     'generos': generos or ['Sin clasificar'], 'publico': publico, 'edad': '', 'autor': '',
                     'direccion': '', 'compania': '', 'reparto': [], 'equipo': [],
                     'duracion': int(dur.group(1)) if dur else None,
                     'img': '%s/es/events/getlargeimage?id=%s&w=870' % (AVANTI, i), 'urlOficial': url,
                     'urlDossier': '', 'urlCompra': '', 'precioOficial': '',
                     'urlConvenio': compra[0] if compra else url, 'etqCompra': 'Comprar entradas',
                     'texto': desc.strip()}}


# ---------------------------------------------------------------- Teatro de la Axerquía

def lee_axerquia():
    """Devuelve {'ax-<slug>': {...}} con lo anunciado en la página de la sala en la web oficial."""
    t = pide(OFICIAL + '/teatro/teatro-de-la-axerquia/')
    obras = {}
    for url in dict.fromkeys(re.findall(r'https://teatrocordoba\.es/espectaculo/[a-z0-9-]+/', t)):
        try:
            o = lee_evento_axerquia(url)
        except Exception as e:
            print('  aviso: no pude leer %s: %s' % (url, e))
            continue
        if o:
            obras['ax-' + url.rstrip('/').rsplit('/', 1)[-1]] = o
        time.sleep(0.3)
    return obras


def lee_evento_axerquia(url):
    t = pide(url)
    x = texto_plano(re.sub(r'<nav.*?</nav>', '', t, flags=re.S))
    i = x.find('Buscar:\n')
    cab = x[i + 8:].split('\n') if i >= 0 else []
    if 'Comprar Entradas' not in cab[:14] or 'Axerqu' not in ' '.join(cab[:14]):
        return None
    cab = cab[:cab.index('Comprar Entradas')]
    sala = next(n for n, l in enumerate(cab) if 'Axerqu' in l)
    ft = re.search(r'Ficha técnica(.*?)Espectáculos relacionados', x, re.S)
    ft = ft.group(1) if ft else ''
    f = re.search(r'(\d\d)/(\d\d)/(\d{4})', ft)
    hora = re.search(r'(\d{1,2})[:.](\d\d) ?h', ' '.join(cab[sala:])) or re.search(r'(\d{1,2}):(\d\d)', ft[f.end():] if f else '')
    if not f or not hora:
        return None
    precio = next((l for l in cab[sala:] if '€' in l), '')
    cents = [int(round(float(v.replace(',', '.')) * 100)) for v in re.findall(r'(\d+(?:[.,]\d+)?) ?€', precio)]
    zonas = [{'n': 'Según zona' if len(set(cents)) > 1 else 'Entrada', 'min': min(cents), 'max': max(cents), 'disp': None}] if cents else []
    og = dict(re.findall(r'<meta property="og:(\w+)" content="([^"]*)"', t))
    cuerpo = re.search(r'\nCOMPRAR ENTRADAS\nInformación\n(.*?)\nCondiciones de Venta y Acceso\n', x, re.S)
    cuerpo = cuerpo.group(1) if cuerpo else ''
    # solo vale un enlace a la venta de ESTE espectáculo; los `main.php?Nivel=Evento` de la
    # web oficial son del menú y salen en todas las páginas
    compra = re.findall(r'href="(https?://[a-z0-9.-]+/espectaculo/[^"]+)"', re.sub(r'https://teatrocordoba\.es/', '', t))
    return {'nombre': limpio(cab[0]), 'rec': 'AXE', 'tipo': '', 'desc': [],
            'sesiones': [{'fecha': '%s-%s-%sT%02d:%s:00' % (f.group(3), f.group(2), f.group(1), int(hora.group(1)), hora.group(2)),
                          'min': min(cents) if cents else None, 'max': max(cents) if cents else None, 'disp': None,
                          'total': None, 'zonas': zonas, 'dtos': [], 'pctConv': 0}],
            'auto': {'titulo': titulo_capitalizado(cab[0]), 'sub': ' · '.join(cab[1:sala]),
                     'generos': ['Sin clasificar'], 'publico': 'Sin clasificar', 'edad': '', 'autor': '',
                     'direccion': '', 'compania': '', 'reparto': [], 'equipo': [], 'duracion': None,
                     'img': og.get('image', ''), 'urlOficial': url, 'urlDossier': '', 'urlCompra': '',
                     'precioOficial': '', 'urlConvenio': compra[0] if compra else url,
                     'etqCompra': 'Comprar entradas' if compra else 'Venta en la web oficial',
                     'texto': cuerpo.strip()}}


# ---------------------------------------------------------------- montaje

def monta(janto, fichas, estado, hoy):
    pendientes = lee_json('pendientes.json', {})
    obras, nuevas = [], []
    vistos = estado.setdefault('vistos', {})
    # la primera vez que se lee una fuente no se avisa de todo su catálogo
    def fuente(k):
        return k[:2] if k[:2] in EXTERNAS else 'janto'
    estrena = {f: not any(fuente(k) == f for k in vistos) for f in list(EXTERNAS) + ['janto']}
    for eid, j in janto.items():
        es_avanti = fuente(eid) != 'janto'   # fuente externa: sin aforo y con datos básicos en j['auto']
        if eid not in vistos:
            vistos[eid] = {'nombre': j['nombre'], 'desde': None if estrena[fuente(eid)] else hoy}
            if not estrena[fuente(eid)]:
                nuevas.append(eid)
        f = fichas.get(eid)
        if es_avanti:
            auto = dict(j['auto'])
            texto = auto.pop('texto', '')
            if f:
                pendientes.pop(eid, None)
                f = dict(auto, **f)
            else:
                pendientes[eid] = {'nombre': j['nombre'], 'urlOficial': auto['urlOficial'], 'texto': texto}
                f = dict(auto, resumen='Evento recién anunciado: todavía no tiene resumen. '
                                       'Mira la ficha del teatro para saber de qué va.')
        elif not f:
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
                 urlConvenio=o.get('urlConvenio') or '%s?Nivel=Evento&idEvento=%s&idRecinto=%s' % (PORTADA, eid, j['rec']),
                 nuevo=bool(desde) and (datetime.date.fromisoformat(hoy) - datetime.date.fromisoformat(desde)).days <= DIAS_NUEVO)
        gen = [s for s in j['sesiones'] if not s.get('escolar') and (es_avanti or s.get('min') is not None)]
        if not gen:
            continue
        nums = [int(v) * 100 for v in re.findall(r'(\d+)\s*(?:€|a\b)', o.get('precioOficial') or '')]
        if nums and not es_avanti and (min(nums) != min(s['min'] for s in gen) or max(nums) != max(s['max'] for s in gen)):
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
    hoy = ahora.date().isoformat()
    janto = lee_janto()
    if len(janto) < 3:
        print('ERROR: la venta de convenios devolvió %d obras; no toco la página.' % len(janto))
        return 2
    ahora_iso = ahora.strftime('%Y-%m-%dT%H:%M')
    for cache, lector, nombre, puede_estar_vacia in (('avanti_cache.json', lee_avanti, 'Teatro Avanti', False),
                                                     ('axerquia_cache.json', lee_axerquia, 'Teatro de la Axerquía', True)):
        try:
            externas = lector()
            if not externas and not puede_estar_vacia:
                raise RuntimeError('la web no lista ningún evento')
            guarda_json(cache, externas)
        except Exception as e:
            externas = lee_json(cache, {})
            print('  aviso: no pude leer el %s (%s); uso los %d eventos de la última vez.' % (nombre, e, len(externas)))
        for k, v in externas.items():
            if any(s['fecha'] >= ahora_iso for s in v['sesiones']):
                janto[k] = v
    fichas = lee_json('fichas.json', {})
    estado = lee_json('estado.json', {})
    antes = estado.get('ultima', {})
    obras, nuevas, pendientes = monta(janto, fichas, estado, hoy)

    ahora_d = {o['id']: {'titulo': o['titulo'], 'sala': o['sala'],
                         'disp': None if any(s['disp'] is None for s in o['sesiones']) else sum(s['disp'] for s in o['sesiones']),
                         'fechas': sorted(s['fecha'] for s in o['sesiones'])} for o in obras}
    nov = {'fecha': ahora.strftime('%Y-%m-%d %H:%M'), 'total': len(obras),
           'nuevas': [{'id': i, 'titulo': ahora_d[i]['titulo'], 'sala': ahora_d[i]['sala'], 'fechas': ahora_d[i]['fechas']} for i in nuevas if i in ahora_d],
           'retiradas': [v['titulo'] for i, v in antes.items() if i not in ahora_d],
           'agotadas': [v['titulo'] for i, v in ahora_d.items() if v['disp'] == 0 and antes.get(i, {}).get('disp', 1) > 0],
           'cambio_fechas': [v['titulo'] for i, v in ahora_d.items() if i in antes and antes[i].get('fechas') != v['fechas']],
           'sin_ficha': [{'id': i, 'nombre': p.get('nombre', ''), 'urlOficial': p.get('urlOficial', '')} for i, p in pendientes.items()]}
    estado['ultima'] = ahora_d
    guarda_json('estado.json', estado)
    guarda_json('novedades.json', nov)
    if nov['nuevas']:
        # cola de avisos por correo: se vacía cuando el aviso se ha enviado
        guarda_json('avisos_pendientes.json', lee_json('avisos_pendientes.json', []) + nov['nuevas'])

    generado = ahora.strftime('%Y-%m-%dT%H:%M:%S')
    escribe('pagina.html', ruta('index.html'), obras, generado)

    print('Cartelera actualizada: %d espectáculos.' % len(obras))
    print('NUEVAS: %d' % len(nov['nuevas']))
    for n in nov['nuevas']:
        print('  + %s · %s (%s)' % (n['titulo'], n['sala'], ', '.join(f[:16].replace('T', ' ') for f in n['fechas'])))
    for clave, texto in (('retiradas', 'Ya no están a la venta'), ('agotadas', 'Se han agotado'), ('cambio_fechas', 'Cambian de fechas')):
        if nov[clave]:
            print('%s: %s' % (texto, '; '.join(nov[clave])))
    if nov['sin_ficha']:
        print('SIN FICHA: %s' % '; '.join(p['nombre'] for p in nov['sin_ficha']))
    if '--publicar' in sys.argv:
        return publica(ahora)
    return 0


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
