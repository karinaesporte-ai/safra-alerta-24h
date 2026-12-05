#!/usr/bin/env python3
"""SAFRA ALERTA 24H: coletor determinístico (worker do supervisor.py).

Lê fontes oficiais, filtra por código IBGE ou lista explícita de municípios,
persiste histórico em SQLite e publica um snapshot JSON de forma atômica.
Não usa IA, não inventa gravidade nem vigência.

Contrato com supervisor.py: stdout só um JSON pequeno.
  sucesso: {"ok": true, "committed": true}
  falha:   {"ok": false, "committed": false, "retry_after_seconds": N}  (código 1)
"""
import argparse
import datetime as dt
import email.utils
import hashlib
import html
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

UTC = dt.timezone.utc
BRT = dt.timezone(dt.timedelta(hours=-3))  # SC sem horário de verão desde 2019
CAP = '{urn:oasis:names:tc:emergency:cap:1.2}'
ATOM = '{http://www.w3.org/2005/Atom}'
UA = 'SafraAlerta24h/2.1'
SAFE_HOSTS = ('www.defesacivil.sc.gov.br', 'defesacivil.sc.gov.br', 'alertas2.inmet.gov.br',
              'portal.inmet.gov.br', 'idap.mdr.gov.br', 'www.gov.br')


class FetchError(Exception):
    def __init__(self, msg, retry_after=0):
        super().__init__(msg)
        self.retry_after = retry_after


def now_utc():
    return dt.datetime.now(UTC).replace(microsecond=0)


def iso(d):
    return d.astimezone(UTC).isoformat() if d else None


def norm(s):
    return unicodedata.normalize('NFC', ' '.join(str(s).split())).casefold()


def safe_url(u, fallback):
    u = (u or '').strip()
    m = re.match(r'^https://([^/\s?#]+)(/[^\s"<>]*)?$', u)
    return u if m and m.group(1).lower() in SAFE_HOSTS else fallback


def text_of(fragment):
    return ' '.join(html.unescape(re.sub(r'<[^>]+>', ' ', fragment or '')).split())


# ---------------------------------------------------------------- coleta HTTP
def fetch(url, max_bytes, timeout, cond):
    headers = {'User-Agent': UA, 'Accept-Encoding': 'identity'}
    if cond.get('etag'):
        headers['If-None-Match'] = cond['etag']
    if cond.get('last_modified'):
        headers['If-Modified-Since'] = cond['last_modified']
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(max_bytes + 1)
            if len(body) > max_bytes:
                raise FetchError('resposta_grande_demais')
            return body, {'etag': r.headers.get('ETag'), 'last_modified': r.headers.get('Last-Modified')}
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return None, cond
        ra = e.headers.get('Retry-After', '') if e.headers else ''
        raise FetchError(f'http_{e.code}', int(ra) if ra.isdigit() else 0)
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        reason = getattr(e, 'reason', e)
        detail = type(reason).__name__ + ':' + str(getattr(reason, 'reason', '') or getattr(reason, 'errno', '') or '')
        raise FetchError(('URLError:' if isinstance(e, urllib.error.URLError) else '') + detail[:60])


def fetch_retry(url, max_bytes, timeout, cond):
    # Uma nova tentativa só para conexão derrubada no meio (não para timeout nem HTTP).
    try:
        return fetch(url, max_bytes, timeout, cond)
    except FetchError as e:
        if not any(k in str(e) for k in ('RemoteDisconnected', 'ConnectionReset', 'IncompleteRead')):
            raise
        time.sleep(3)
        return fetch(url, max_bytes, timeout, cond)


# ---------------------------------------------------------------- adaptadores
def parse_idap(body, cities, cfg):
    root = ET.fromstring(body)
    out = []
    for entry in root.iter(ATOM + 'entry'):
        alert = entry.find(f'{ATOM}content/{CAP}alert')
        if alert is None:
            continue
        g = lambda el, t: (el.findtext(CAP + t) or '').strip()
        refs = [r.split(',')[1] for r in g(alert, 'references').split() if r.count(',') >= 2]
        infos = alert.findall(CAP + 'info')
        info = next((i for i in infos if g(i, 'language').lower().startswith('pt')), infos[0] if infos else None)
        if info is None:
            continue
        codes = set()
        areas = []
        for area in info.findall(CAP + 'area'):
            areas.append(g(area, 'areaDesc'))
            for gc in area.findall(CAP + 'geocode'):
                if g(gc, 'valueName').upper() == 'IBGE':
                    codes.add(g(gc, 'value'))
        hit = sorted(codes & set(cities))
        msg_type = g(alert, 'msgType') or 'Alert'
        if not hit and not (refs and msg_type in ('Update', 'Cancel')):
            continue
        sent = parse_dt(g(alert, 'sent'))
        onset = parse_dt(g(info, 'onset')) or parse_dt(g(info, 'effective')) or sent
        expires = parse_dt(g(info, 'expires'))
        flag = 'oficial' if expires else 'desconhecida'
        if expires and onset and (expires - onset).days > cfg['max_plausible_validity_days']:
            flag = 'anomala'
        out.append(dict(
            source='idap_cap', source_id=g(alert, 'identifier'), msg_type=msg_type, references=refs,
            status=g(alert, 'status'), title=g(info, 'headline') or g(info, 'event'),
            event=g(info, 'event'), description=g(info, 'description'), severity=g(info, 'severity'),
            sender=g(info, 'senderName') or g(alert, 'sender'), issued_at=iso(sent),
            valid_from=iso(onset), valid_until=iso(expires), validity=flag, cities=hit,
            evidence='geocode_ibge', evidence_text='Geocódigo IBGE no aviso CAP: ' + ', '.join(hit),
            area=' | '.join(a for a in areas if a)[:300], instructions=g(info, 'instruction'),
            url=safe_url(g(info, 'web'), 'https://idap.mdr.gov.br/')))
    return out


def parse_inmet(body, cities, cfg):
    data = json.loads(body)
    out = []
    for bucket in ('hoje', 'futuro'):
        for a in data.get(bucket) or []:
            codes = {c.strip() for c in str(a.get('geocodes') or '').split(',') if c.strip()}
            hit = sorted(codes & set(cities))
            if not hit:
                continue
            start = parse_local(a.get('inicio'))
            end = parse_local(a.get('fim'))
            flag = 'oficial' if end else 'desconhecida'
            if start and end and (end - start).days > cfg['max_plausible_validity_days']:
                flag = 'anomala'
            closed = str(a.get('encerrado')).lower() == 'true'
            out.append(dict(
                source='inmet', source_id=str(a.get('codigo') or a.get('id')),
                msg_type='Cancel' if closed else ('Update' if str(a.get('alterado')).lower() == 'true' else 'Alert'),
                references=[str(a['referencia'])] if a.get('referencia') not in (None, 'null', '') else [],
                status='Actual', title=str(a.get('descricao') or 'Aviso meteorológico'),
                event=str(a.get('descricao') or ''), description=str(a.get('riscos') or ''),
                severity=str(a.get('severidade') or ''), sender='Inmet',
                issued_at=None,  # created_at do Inmet é só a data gravada como meia-noite UTC; não serve como hora de emissão
                valid_from=iso(start),
                valid_until=iso(end), validity=flag, cities=hit, evidence='geocode_ibge',
                evidence_text='Código IBGE no campo geocodes do Inmet: ' + ', '.join(hit),
                area='', instructions=str(a.get('instrucoes') or ''), url='https://alertas2.inmet.gov.br/'))
    return out


LEVEL = re.compile(r'^\s*(ALERTA MÁXIMO|ALERTA|ATENÇÃO|OBSERVAÇÃO)\s*[–—-]\s*(\d{2})/(\d{2})\s+(\d{2})[:h](\d{2})', re.I)
MUNIS = re.compile(r'para (?:as áreas d)?(?:os|o) munic[ií]pios? de (.+?)(?=\s+(?:na|nas|no|nos|até|durante|a partir)\s|\.|$)', re.I)
REGIONS = re.compile(r'regi(?:ão|ões) d[oa]s? (.+?)(?=\s+(?:na|nas|no|nos|até|durante)\s|\.|$)', re.I)
HOURS = re.compile(r'(?:nas? )?próxim[ao]s? (?:(\d+)\s*h(?:oras?)?\s*(?:e\s*)?(\d+)?\s*(?:min(?:utos)?)?|hora)', re.I)


def split_list(seg):
    return [p.strip(' .;') for p in re.split(r',\s*|\s+e\s+', seg) if p.strip(' .;')]


def parse_dcsc(body, cities, cfg):
    root = ET.fromstring(body)
    names = {norm(n): c for c, n in cities.items()}
    regions = {norm(k): v for k, v in cfg.get('dcsc_region_candidates', {}).items() if not k.startswith('_')}
    out = []
    for item in root.iter('item'):
        title = text_of(item.findtext('title'))
        content = text_of(item.findtext('{http://purl.org/rss/1.0/modules/content/}encoded') or item.findtext('description'))
        pub = email.utils.parsedate_to_datetime(item.findtext('pubDate')) if item.findtext('pubDate') else None
        m = LEVEL.match(title)
        if not m:
            continue
        level = m.group(1).upper()
        short = title[m.end():].lstrip(' –—-').strip() or title
        issued = None
        if pub:
            day, mon, hh, mm = (int(x) for x in m.group(2, 3, 4, 5))
            year = pub.year - (1 if mon > pub.month + 1 else 0)
            try:
                issued = dt.datetime(year, mon, day, hh, mm, tzinfo=BRT)
            except ValueError:
                issued = None
        first_par = content.split('A Secretaria')[0]
        hit, evidence, ev_text = [], None, ''
        mm_ = MUNIS.search(first_par)
        if mm_:
            listed = split_list(mm_.group(1))
            hit = sorted({names[norm(x)] for x in listed if norm(x) in names})
            if hit:
                evidence, ev_text = 'lista_municipios', 'Município citado nominalmente no aviso.'
        if not hit:
            rm = REGIONS.search(first_par)
            if rm:
                cand = set()
                for r in split_list(rm.group(1)):
                    cand.update(regions.get(norm(r), []))
                if cand:
                    hit = sorted(cand & set(cities))
                    evidence = 'regiao_citada'
                    ev_text = 'Aviso cita a região, não o município. Abrangência a confirmar.'
        if not hit:
            continue
        until, flag = None, 'desconhecida'
        hm = HOURS.search(first_par)
        if hm and issued:
            h = int(hm.group(1)) if hm.group(1) else 1
            mins = int(hm.group(2)) if hm.group(2) else 0
            until, flag = issued + dt.timedelta(hours=h, minutes=mins), 'calculada'
        link = item.findtext('link') or ''
        out.append(dict(
            source='dcsc_rss', source_id=(item.findtext('guid') or link).strip(), msg_type='Alert', references=[],
            status='Actual', title=short, title_original=title, event=level, description=first_par, severity=level,
            sender='Defesa Civil de Santa Catarina', issued_at=iso(issued or pub), valid_from=iso(issued or pub),
            valid_until=iso(until), validity=flag, cities=hit, evidence=evidence, evidence_text=ev_text,
            area='', instructions='Em caso de emergência, acione o Corpo de Bombeiros pelo 193 ou a Defesa Civil pelo 199.',
            url=safe_url(link, cfg['official_alerts_page'])))
    return out


def parse_dt(s):
    if not s:
        return None
    try:
        d = dt.datetime.fromisoformat(s.replace('Z', '+00:00'))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def parse_local(s):
    try:
        return dt.datetime.strptime(str(s), '%Y-%m-%d %H:%M').replace(tzinfo=BRT)
    except (TypeError, ValueError):
        return None


ADAPTERS = {'idap_cap': (parse_idap, 'xml'), 'inmet': (parse_inmet, 'json'), 'dcsc_rss': (parse_dcsc, 'xml')}


# ---------------------------------------------------------------- persistência
SCHEMA = '''
CREATE TABLE IF NOT EXISTS alerts(source TEXT, source_id TEXT, data TEXT, hash TEXT, first_seen TEXT,
  last_seen TEXT, cancelled_at TEXT, superseded_by TEXT, PRIMARY KEY(source, source_id));
CREATE TABLE IF NOT EXISTS changes(source TEXT, source_id TEXT, at TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS source_status(source TEXT PRIMARY KEY, last_attempt TEXT, last_success TEXT,
  error TEXT, etag TEXT, last_modified TEXT, items INTEGER);
'''


def store(db, recs, at):
    # Alertas primeiro, depois atualizações e cancelamentos, qualquer que seja a ordem do feed.
    order = {'Alert': 0, 'Update': 1, 'Cancel': 2}
    for r in sorted(recs, key=lambda x: order.get(x['msg_type'], 0)):
        if r['msg_type'] in ('Update', 'Cancel'):
            for ref in r['references']:
                col = 'cancelled_at' if r['msg_type'] == 'Cancel' else 'superseded_by'
                val = at if r['msg_type'] == 'Cancel' else r['source_id']
                db.execute(f'UPDATE alerts SET {col}=? WHERE source=? AND source_id=? AND {col} IS NULL',
                           (val, r['source'], ref))
        if r['msg_type'] == 'Cancel':
            # Cancelamento nunca vira alerta ativo. No Inmet o próprio registro chega com encerrado=true.
            db.execute('UPDATE alerts SET cancelled_at=? WHERE source=? AND source_id=? AND cancelled_at IS NULL',
                       (at, r['source'], r['source_id']))
            continue
        data = json.dumps(r, ensure_ascii=False, sort_keys=True)
        h = hashlib.sha256(data.encode()).hexdigest()
        row = db.execute('SELECT hash FROM alerts WHERE source=? AND source_id=?', (r['source'], r['source_id'])).fetchone()
        if row is None:
            db.execute('INSERT INTO alerts VALUES(?,?,?,?,?,?,NULL,NULL)', (r['source'], r['source_id'], data, h, at, at))
            db.execute('INSERT INTO changes VALUES(?,?,?,?)', (r['source'], r['source_id'], at, data))
        elif row[0] != h:
            db.execute('UPDATE alerts SET data=?, hash=?, last_seen=? WHERE source=? AND source_id=?',
                       (data, h, at, r['source'], r['source_id']))
            db.execute('INSERT INTO changes VALUES(?,?,?,?)', (r['source'], r['source_id'], at, data))
        else:
            db.execute('UPDATE alerts SET last_seen=? WHERE source=? AND source_id=?', (at, r['source'], r['source_id']))


# ---------------------------------------------------------------- snapshot
def build_snapshot(db, cfg, now, simulated):
    cities = cfg['municipalities']
    stale = cfg['stale_after_seconds']
    srcs = {}
    for s, la, ls, err, items in db.execute('SELECT source,last_attempt,last_success,error,items FROM source_status'):
        if not cfg['sources'].get(s, {}).get('enabled'):
            continue
        fresh = bool(ls) and (now - parse_dt(ls)).total_seconds() <= stale
        srcs[s] = dict(last_attempt=la, last_success=ls, ok=fresh and not err, error=err, items=items)
    active, upcoming, uncertain, history = [], [], [], []
    for data, cancelled, superseded in db.execute('SELECT data,cancelled_at,superseded_by FROM alerts ORDER BY first_seen DESC'):
        r = json.loads(data)
        r['municipios'] = [cities[c] for c in r['cities'] if c in cities]
        start, end = parse_dt(r['valid_from']), parse_dt(r['valid_until'])
        issued = parse_dt(r['issued_at'])
        if r['status'] != 'Actual':
            continue
        if cancelled or superseded:
            r['encerramento'] = 'cancelado' if cancelled else 'substituído'
            history.append(r)
        elif r['validity'] in ('desconhecida', 'anomala') or r['evidence'] == 'regiao_citada':
            if r['validity'] == 'anomala' or end is None:
                recent = bool(issued) and (now - issued).total_seconds() < 86400
            else:
                recent = end > now
            if not recent:
                r['encerramento'] = 'expirado'
            (uncertain if recent else history).append(r)
        elif end and end <= now:
            r['encerramento'] = 'expirado'
            history.append(r)
        elif start and start > now:
            upcoming.append(r)
        else:
            active.append(r)
    ok_count = sum(1 for s in srcs.values() if s['ok'])
    if not srcs or ok_count == 0:
        state = 'indisponivel'
    elif active:
        state = 'alerta'
    elif ok_count < len(srcs):
        state = 'parcial'
    else:
        state = 'nenhum'
    successes = [s['last_success'] for s in srcs.values() if s['last_success']]
    return dict(schema=1, generated_at=iso(now), simulacao=bool(simulated), estado=state,
                ultima_consulta_ok=max(successes) if successes else None, fontes=srcs,
                ativos=active, proximos=upcoming, incertos=uncertain, historico=history[:30],
                municipios=cities, link_oficial=cfg['official_alerts_page'],
                cobertura='Fontes automáticas: IDAP (CAP), Inmet e RSS da Defesa Civil SC. Avisos fora delas não aparecem aqui.')


def write_atomic(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, path)


# ---------------------------------------------------------------- ciclo
def run(cfg, db_path, out_path, fixtures=None, now=None):
    now = now or now_utc()
    at = iso(now)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(db_path, timeout=30)
    db.executescript(SCHEMA)
    retry, ok_any = 0, False
    try:
        with db:  # uma transação: falha parcial não apaga dados anteriores
            for name, scfg in cfg['sources'].items():
                if not scfg.get('enabled') or name not in ADAPTERS:
                    continue
                parser, ext = ADAPTERS[name]
                row = db.execute('SELECT etag,last_modified FROM source_status WHERE source=?', (name,)).fetchone()
                cond = {'etag': row[0], 'last_modified': row[1]} if row else {}
                db.execute('INSERT OR IGNORE INTO source_status(source) VALUES(?)', (name,))
                db.execute('UPDATE source_status SET last_attempt=? WHERE source=?', (at, name))
                try:
                    if fixtures is not None:
                        f = Path(fixtures) / f'{name}.{ext}'
                        if not f.exists():
                            raise FetchError('fonte_indisponivel_simulada')
                        body, meta = f.read_bytes(), {}
                    else:
                        body, meta = fetch_retry(scfg['url'], scfg['max_bytes'], scfg.get('timeout_seconds', cfg['collector_timeout_seconds'] / 4), cond)
                    if body is not None:
                        recs = parser(body, cfg['municipalities'], cfg)
                        store(db, recs, at)
                        db.execute('UPDATE source_status SET items=?, etag=?, last_modified=? WHERE source=?',
                                   (len(recs), meta.get('etag'), meta.get('last_modified'), name))
                    db.execute('UPDATE source_status SET last_success=?, error=NULL WHERE source=?', (at, name))
                    ok_any = True
                except FetchError as e:
                    retry = max(retry, e.retry_after)
                    db.execute('UPDATE source_status SET error=? WHERE source=?', (str(e)[:80], name))
                except (ET.ParseError, json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
                    db.execute('UPDATE source_status SET error=? WHERE source=?', ('formato_invalido:' + type(e).__name__, name))
        snap = build_snapshot(db, cfg, now, fixtures is not None)
        write_atomic(out_path, snap)
    finally:
        db.close()
    return ok_any, retry, snap


def main():
    p = argparse.ArgumentParser(description=__doc__)
    base = Path(__file__).resolve().parent
    p.add_argument('--config', type=Path, default=base / 'config.json')
    p.add_argument('--db', type=Path, default=base / 'data' / 'safra.db')
    p.add_argument('--out', type=Path, default=base / 'public' / 'alertas.json')
    p.add_argument('--fixtures', type=Path, help='lê arquivos locais (teste); marca o snapshot como simulação')
    a = p.parse_args()
    cfg = json.loads(a.config.read_text(encoding='utf-8'))
    if os.environ.get('SAFRA_PRODUCTION') == '1':  # liga a produção só no agendador autorizado (GitHub Actions)
        cfg['production_enabled'] = True
    if a.fixtures is None and not cfg.get('production_enabled'):
        print(json.dumps({'ok': False, 'committed': False, 'retry_after_seconds': 1800, 'error': 'production_disabled'}))
        return 1
    try:
        ok, retry, _ = run(cfg, a.db, a.out, a.fixtures)
    except (sqlite3.Error, OSError) as e:
        print(json.dumps({'ok': False, 'committed': False, 'retry_after_seconds': 120, 'error': type(e).__name__}))
        return 1
    if ok:
        print(json.dumps({'ok': True, 'committed': True}))
        return 0
    print(json.dumps({'ok': False, 'committed': False, 'retry_after_seconds': max(retry, 120)}))
    return 1


if __name__ == '__main__':
    sys.exit(main())
