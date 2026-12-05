"""Testes de aceitação do coletor (TESTES-E-INTEGRACAO.md). Rodar: python -I -m unittest discover -s tests -v"""
import datetime as dt
import http.server
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP))
import coletor  # noqa: E402

FIX = APP / 'tests' / 'fixtures'
NOW = dt.datetime(2026, 12, 5, 15, 0, tzinfo=dt.timezone.utc)  # 12:00 em Brasília


def cfg():
    return json.loads((APP / 'config.json').read_text(encoding='utf-8'))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.db, self.out = self.tmp / 'safra.db', self.tmp / 'alertas.json'

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def run_at(self, now=NOW, fixtures=FIX):
        ok, retry, snap = coletor.run(cfg(), self.db, self.out, fixtures, now)
        return ok, snap

    @staticmethod
    def ids(lst):
        return {a['source_id'] for a in lst}


class Aceitacao(Base):
    def test_alerta_oficial_para_uma_cidade(self):
        _, s = self.run_at()
        a = next(x for x in s['ativos'] if x['source_id'].endswith('?p=90001'))
        self.assertEqual(a['municipios'], ['Rancho Queimado'])
        self.assertEqual(a['evidence'], 'lista_municipios')

    def test_regional_fica_incerto(self):
        _, s = self.run_at()
        self.assertIn('https://www.defesacivil.sc.gov.br/?p=90002', self.ids(s['incertos']))
        self.assertNotIn('https://www.defesacivil.sc.gov.br/?p=90002', self.ids(s['ativos']))

    def test_cidade_fora_do_recorte_e_homonimo(self):
        _, s = self.run_at()
        todos = s['ativos'] + s['incertos'] + s['historico'] + s['proximos']
        self.assertNotIn('https://www.defesacivil.sc.gov.br/?p=90003', self.ids(todos))  # Santa Rosa do Sul, Braço do Norte
        self.assertNotIn('900002/2026', self.ids(todos))  # MG
        self.assertNotIn('urn:oid:2.49.0.0.76.0.2026.99002.1', self.ids(todos))

    def test_novas_cidades_e_homonimos_de_sao_jose(self):
        src = (FIX / 'dcsc_rss.xml').read_text(encoding='utf-8')
        a = src.rfind('<item>', 0, src.index('?p=90003'))
        b = src.index('</item>', a) + 7
        item = src[a:b]
        def var(pid, munis):
            return item.replace('?p=90003', '?p=' + pid).replace('Santa Rosa do Sul, Praia Grande e Braço do Norte', munis)
        body = src[:a] + var('91001', 'São José do Cedro e São José do Cerrito') + var('91002', 'São José, Palhoça e Florianópolis') + var('91003', 'Santo Amaro da Imperatriz e Águas Mornas') + src[b:]
        c = cfg()
        recs = {r['source_id'].rsplit('=', 1)[1]: r for r in coletor.parse_dcsc(body.encode('utf-8'), c['municipalities'], c)}
        self.assertNotIn('91001', recs)
        self.assertEqual(sorted(recs['91002']['cities']), ['4205407', '4211900', '4216602'])
        self.assertEqual(sorted(recs['91003']['cities']), ['4200606', '4215703'])

    def test_atualizacao_sem_duplicar(self):
        _, s = self.run_at()
        self.assertIn('900003/2026', self.ids(s['ativos']))
        self.assertNotIn('900001/2026', self.ids(s['ativos']))
        self.assertEqual(next(h for h in s['historico'] if h['source_id'] == '900001/2026')['encerramento'], 'substituído')
        con = sqlite3.connect(self.db)
        before = con.execute('SELECT COUNT(*) FROM alerts').fetchone()[0]
        con.close()
        _, s2 = self.run_at(NOW + dt.timedelta(minutes=2))
        con = sqlite3.connect(self.db)
        self.assertEqual(con.execute('SELECT COUNT(*) FROM alerts').fetchone()[0], before)
        self.assertEqual(con.execute('SELECT COUNT(*) FROM changes').fetchone()[0], before)  # sem nova versão
        con.close()
        self.assertEqual(len(s2['ativos']), len(s['ativos']))

    def test_cancelamento(self):
        _, s = self.run_at()
        self.assertNotIn('900004/2026', self.ids(s['ativos']))
        self.assertNotIn('900005/2026', self.ids(s['ativos'] + s['incertos']))
        self.assertEqual(next(h for h in s['historico'] if h['source_id'] == '900004/2026')['encerramento'], 'cancelado')

    def test_vigencia_desconhecida_e_anomala(self):
        _, s = self.run_at()
        inc = {a['source_id']: a for a in s['incertos']}
        self.assertEqual(inc['https://www.defesacivil.sc.gov.br/?p=90004']['validity'], 'desconhecida')
        self.assertEqual(inc['900006/2026']['validity'], 'anomala')

    def test_expiracao_vai_para_historico(self):
        self.run_at()
        _, s = self.run_at(NOW + dt.timedelta(hours=14))  # 02:00 de 06/12
        self.assertNotIn('900003/2026', self.ids(s['ativos']))
        self.assertIn('900003/2026', self.ids(s['historico']))
        self.assertIn('urn:oid:2.49.0.0.76.0.2026.99003.1', self.ids(s['ativos']))  # aviso de 06/12 começou

    def test_fuso_horario(self):
        _, s = self.run_at()
        h = next(x for x in s['historico'] if x['source_id'].endswith('?p=90005'))
        self.assertEqual(h['issued_at'], '2026-12-02T20:28:00+00:00')
        self.assertEqual(h['valid_until'], '2026-12-02T21:58:00+00:00')  # 1h30 depois

    def test_proximo_aviso_separado(self):
        _, s = self.run_at()
        self.assertIn('urn:oid:2.49.0.0.76.0.2026.99003.1', self.ids(s['proximos']))

    def test_exercicio_nao_aparece(self):
        _, s = self.run_at()
        self.assertNotIn('900007/2026', self.ids(s['ativos'] + s['incertos'] + s['historico']))

    def test_conteudo_malicioso(self):
        _, s = self.run_at()
        a = next(x for x in s['ativos'] if x['source_id'] == '900008/2026')
        self.assertEqual(a['url'], 'https://idap.mdr.gov.br/')
        self.assertEqual(coletor.safe_url('https://evil.example/x', 'F'), 'F')
        self.assertEqual(coletor.safe_url('https://www.defesacivil.sc.gov.br/a" onclick=x', 'F'), 'F')

    def test_estado_alerta(self):
        _, s = self.run_at()
        self.assertEqual(s['estado'], 'alerta')
        self.assertTrue(s['simulacao'])


class Falhas(Base):
    def partial(self, keep):
        d = self.tmp / 'fx'
        d.mkdir(exist_ok=True)
        for f in FIX.iterdir():
            if f.name.split('.')[0] in keep:
                shutil.copy(f, d / f.name)
        return d

    def test_fonte_indisponivel(self):
        self.run_at()
        ok, s = self.run_at(NOW + dt.timedelta(minutes=2), self.partial({'inmet', 'dcsc_rss'}))
        self.assertTrue(ok)
        self.assertFalse(s['fontes']['idap_cap']['ok'])
        self.assertEqual(s['fontes']['idap_cap']['error'], 'fonte_indisponivel_simulada')
        self.assertIn('900003/2026', self.ids(s['ativos']))  # dado anterior preservado, não vira lista vazia

    def test_desaparecer_do_feed_nao_cancela(self):
        self.run_at()
        empty = self.tmp / 'vazio'
        empty.mkdir()
        (empty / 'idap_cap.xml').write_text('<feed xmlns="http://www.w3.org/2005/Atom"/>')
        shutil.copy(FIX / 'inmet.json', empty)
        shutil.copy(FIX / 'dcsc_rss.xml', empty)
        _, s = self.run_at(NOW + dt.timedelta(minutes=2), empty)
        self.assertIn('900003/2026', self.ids(s['ativos']))

    def test_todas_fora_do_ar(self):
        ok, s = self.run_at(fixtures=self.partial(set()))
        self.assertFalse(ok)
        self.assertEqual(s['estado'], 'indisponivel')
        self.assertTrue(self.out.exists())

    def test_dados_velhos_ficam_indisponiveis(self):
        self.run_at()
        _, s = self.run_at(NOW + dt.timedelta(hours=1), self.partial(set()))
        self.assertEqual(s['estado'], 'indisponivel')
        self.assertEqual(s['ultima_consulta_ok'], '2026-12-05T15:00:00+00:00')

    def test_nenhum_alerta_localizado(self):
        d = self.tmp / 'limpo'
        d.mkdir()
        (d / 'idap_cap.xml').write_text('<feed xmlns="http://www.w3.org/2005/Atom"/>')
        (d / 'inmet.json').write_text('{"hoje":[],"futuro":[]}')
        (d / 'dcsc_rss.xml').write_text('<rss><channel></channel></rss>')
        ok, s = self.run_at(fixtures=d)
        self.assertTrue(ok)
        self.assertEqual(s['estado'], 'nenhum')

    def test_formato_invalido(self):
        d = self.partial({'inmet', 'dcsc_rss'})
        (d / 'idap_cap.xml').write_text('<feed><nao fecha')
        _, s = self.run_at(fixtures=d)
        self.assertTrue(s['fontes']['idap_cap']['error'].startswith('formato_invalido'))
        self.assertEqual(s['estado'], 'alerta')  # Inmet e DC SC seguem válidos


class Rede(unittest.TestCase):
    def test_limite_de_consultas_retry_after(self):
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(429)
                self.send_header('Retry-After', '600')
                self.end_headers()

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(('127.0.0.1', 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with self.assertRaises(coletor.FetchError) as cm:
                coletor.fetch(f'http://127.0.0.1:{srv.server_port}/', 1000, 5, {})
            self.assertEqual(cm.exception.retry_after, 600)
        finally:
            srv.shutdown()

    def test_resposta_grande_demais(self):
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'x' * 5000)

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(('127.0.0.1', 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with self.assertRaises(coletor.FetchError):
                coletor.fetch(f'http://127.0.0.1:{srv.server_port}/', 1000, 5, {})
        finally:
            srv.shutdown()


class Integracao(Base):
    def test_supervisor_executa_coletor(self):
        state = self.tmp / 'health'
        r = subprocess.run([sys.executable, '-I', str(APP / 'supervisor.py'), '--state-dir', str(state), '--once',
                            '--authorized', '--', sys.executable, '-I', str(APP / 'coletor.py'),
                            '--fixtures', str(FIX), '--db', str(self.db), '--out', str(self.out)],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        h = json.loads((state / 'health.json').read_text())
        self.assertEqual(h['status'], 'worker_success')

    def test_producao_desligada_bloqueia_rede(self):
        r = subprocess.run([sys.executable, '-I', str(APP / 'coletor.py'), '--db', str(self.db), '--out', str(self.out)],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(json.loads(r.stdout)['error'], 'production_disabled')
        self.assertFalse(self.out.exists())


if __name__ == '__main__':
    unittest.main()
