/* SAFRA ALERTA 24H: renderização da faixa e da central a partir de /alertas.json.
   Todo dado externo entra por textContent; links só https de hosts oficiais. */
(function () {
  'use strict';
  var DATA_URL = (document.currentScript && document.currentScript.dataset.src) || '../public/alertas.json';
  var STALE_MS = 45 * 60 * 1000;  // GitHub Actions: 5 min + atrasos + cache de 5 min do raw.githubusercontent
  var SEV = {
    'OBSERVAÇÃO': ['#F2C200', '#111'], 'ATENÇÃO': ['#F28500', '#111'], 'ALERTA': ['#D7261E', '#fff'], 'ALERTA MÁXIMO': ['#7A1FA2', '#fff'],
    'Perigo Potencial': ['#F2C200', '#111'], 'Perigo': ['#F28500', '#111'], 'Grande Perigo': ['#D7261E', '#fff'],
    'Minor': ['#F2C200', '#111'], 'Moderate': ['#F2C200', '#111'], 'Severe': ['#F28500', '#111'], 'Extreme': ['#D7261E', '#fff']
  };
  var PT = { Minor: 'menor', Moderate: 'moderada', Severe: 'grave', Extreme: 'extrema' };
  var HOSTS = ['www.defesacivil.sc.gov.br', 'defesacivil.sc.gov.br', 'alertas2.inmet.gov.br', 'portal.inmet.gov.br', 'idap.mdr.gov.br', 'www.gov.br'];
  var FONTE = { idap_cap: 'IDAP (Defesa Civil Alerta)', inmet: 'Inmet', dcsc_rss: 'Defesa Civil SC' };
  var RANK = { 'ALERTA MÁXIMO': 9, 'Grande Perigo': 8, 'Extreme': 8, 'ALERTA': 7, 'Perigo': 6, 'Severe': 6, 'ATENÇÃO': 5, 'Perigo Potencial': 3, 'Moderate': 3, 'OBSERVAÇÃO': 2, 'Minor': 1 };

  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = String(text); return e; }
  function safe(u, fb) { try { var x = new URL(u); return x.protocol === 'https:' && HOSTS.indexOf(x.hostname) >= 0 ? x.href : fb; } catch (e) { return fb; } }
  function hora(iso) {
    if (!iso) return 'não informado';
    var d = new Date(iso); if (isNaN(d)) return 'não informado';
    return d.toLocaleString('pt-BR', { timeZone: 'America/Sao_Paulo', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
  }
  function sevLabel(s) { return PT[s] ? s + ' (' + PT[s] + ')' : s; }
  function paint(node, sev) { var c = SEV[sev] || ['#9aa7b4', '#111']; node.style.setProperty('--sev', c[0]); node.style.setProperty('--sevi', c[1]); }
  function estado(s) {
    if (!s || !s.generated_at || Date.now() - new Date(s.generated_at).getTime() > STALE_MS) return 'indisponivel';
    return s.estado;
  }
  function top(list) { return list.slice().sort(function (a, b) { return (RANK[b.severity] || 0) - (RANK[a.severity] || 0); })[0]; }

  function faixa(root, s, central) {
    var st = estado(s), official = (s && s.link_oficial) || 'https://www.defesacivil.sc.gov.br/alerta/';
    root.textContent = '';
    var box = el('a', 'sf-faixa sf-' + st); box.href = central || official; box.target = '_top';
    var id = el('div', 'sf-id'); id.appendChild(el('span', '', 'Jornal da Cidade')); id.appendChild(el('strong', '', 'Defesa Civil 24H'));
    var body = el('div', 'sf-body'), line = el('div', 'sf-line'), meta = el('div', 'sf-meta');
    var badge = el('span', 'sf-sev'), tit = el('span', 'sf-tit');
    if (st === 'alerta') {
      var a = top(s.ativos); paint(box, a.severity);
      badge.textContent = sevLabel(a.severity);
      tit.textContent = (s.ativos.length > 1 ? s.ativos.length + ' avisos vigentes. ' : '') + a.title;
      meta.textContent = (FONTE[a.source] || a.source) + (a.issued_at ? ', emitido ' + hora(a.issued_at) : ', vigente até ' + hora(a.valid_until)) + '. Atinge ' + a.municipios.join(', ') + '. Atualizado ' + hora(s.ultima_consulta_ok);
    } else if (st === 'indisponivel') {
      paint(box, 'ALERTA'); badge.textContent = 'SEM DADOS';
      tit.textContent = 'Atualização indisponível. Consulte a fonte oficial';
      meta.textContent = 'Último dado válido: ' + hora(s && s.ultima_consulta_ok) + '. Emergência: Defesa Civil 199, Bombeiros 193.';
    } else {
      badge.textContent = st === 'parcial' ? 'COBERTURA PARCIAL' : 'SEM AVISOS';
      tit.textContent = 'Nenhum alerta vigente localizado nas fontes consultadas';
      var falhas = Object.keys(s.fontes || {}).filter(function (k) { return !s.fontes[k].ok; }).map(function (k) { return FONTE[k] || k; });
      meta.textContent = 'Última consulta bem-sucedida: ' + hora(s.ultima_consulta_ok) + (falhas.length ? '. Sem resposta: ' + falhas.join(', ') + '; consulte o site oficial.' : '.') + (s.incertos.length ? ' Há aviso regional a confirmar.' : '');
    }
    line.appendChild(badge); line.appendChild(tit); body.appendChild(line); body.appendChild(meta);
    var cta = el('span', 'sf-cta');
    cta.appendChild(el('b', '', 'Ver central')); cta.appendChild(el('span', '', 'Fontes oficiais e orientações'));
    box.appendChild(id); box.appendChild(body); box.appendChild(cta);
    if (s && s.simulacao) box.appendChild(el('span', 'sf-stamp', 'SIMULAÇÃO: NÃO É ALERTA REAL'));
    root.appendChild(box);
  }

  function card(a, old) {
    var c = el('article', 'sf-card' + (old ? ' sf-old' : '')); paint(c, a.severity);
    var h = el('div', 'sf-h'); h.appendChild(el('span', 'sf-badge', sevLabel(a.severity))); h.appendChild(el('span', 'sf-src', (FONTE[a.source] || a.source) + (old ? ', ' + (a.encerramento || 'encerrado') : '')));
    c.appendChild(h); c.appendChild(el('h3', '', a.title));
    var dl = el('dl');
    [['Emissão', hora(a.issued_at)], ['Início', hora(a.valid_from)], ['Fim', a.validity === 'anomala' ? 'data informada é implausível' : hora(a.valid_until) + (a.validity === 'calculada' ? ' (calculado pelo prazo do texto)' : '')], ['Cidades', a.municipios.join(', ')], ['Emissor', a.sender]]
      .forEach(function (r) { dl.appendChild(el('dt', '', r[0])); dl.appendChild(el('dd', '', r[1])); });
    c.appendChild(dl);
    c.appendChild(el('p', 'sf-ev', a.evidence_text));
    if (a.description) c.appendChild(el('p', '', a.description.slice(0, 600)));
    if (a.instructions) c.appendChild(el('p', 'sf-ori', a.instructions.slice(0, 600)));
    var l = el('a', 'sf-of', 'Ver aviso na fonte oficial'); l.href = safe(a.url, 'https://www.defesacivil.sc.gov.br/alerta/'); l.rel = 'noopener'; l.target = '_blank';
    c.appendChild(l);
    return c;
  }

  function central(root, s, cidade) {
    var st = estado(s); root.textContent = '';
    var filt = function (l) { return (l || []).filter(function (a) { return !cidade || a.municipios.indexOf(cidade) >= 0; }); };
    var stat = el('div', 'sf-status');
    Object.keys((s && s.fontes) || {}).forEach(function (k) {
      var f = s.fontes[k], d = el('div'); d.appendChild(el('b', f.ok ? 'sf-okk' : 'sf-bad', f.ok ? 'Funcionando' : 'Sem resposta'));
      d.appendChild(el('span', '', (FONTE[k] || k) + '. Último sucesso ' + hora(f.last_success))); stat.appendChild(d);
    });
    root.appendChild(stat);
    if (s && s.simulacao) root.appendChild(el('p', 'sf-simbar', 'SIMULAÇÃO: dados de teste, não são alertas reais.'));
    var sec = function (t, list, old, empty) {
      root.appendChild(el('h2', '', t));
      if (!list.length) { if (empty) root.appendChild(empty); return; }
      var g = el('div', 'sf-cards'); list.forEach(function (a) { g.appendChild(card(a, old)); }); root.appendChild(g);
    };
    var vazio;
    if (st === 'indisponivel') { vazio = el('div', 'sf-fail'); vazio.appendChild(el('h3', '', 'Atualização indisponível. Consulte a fonte oficial')); vazio.appendChild(el('p', '', 'Último dado válido: ' + hora(s && s.ultima_consulta_ok) + '. Avisos antigos não são mostrados como atuais.')); }
    else { vazio = el('div', 'sf-empty'); vazio.appendChild(el('h3', '', 'Nenhum alerta vigente localizado na última consulta bem-sucedida')); vazio.appendChild(el('p', '', hora(s.ultima_consulta_ok) + '. Ausência de aviso não significa que a cidade esteja segura. ' + s.cobertura)); }
    sec('Avisos vigentes', st === 'indisponivel' ? [] : filt(s.ativos), false, vazio);
    sec('Próximos avisos', filt(s && s.proximos), false, null);
    sec('Abrangência ou vigência a confirmar', filt(s && s.incertos), false, null);
    sec('Histórico', filt(s && s.historico), true, el('p', '', 'Sem histórico registrado.'));
  }

  function load(cb) {
    fetch(DATA_URL, { cache: 'no-cache' }).then(function (r) { if (!r.ok) throw 0; return r.json(); })
      .then(cb, function () { cb(null); });
  }
  window.Safra = {
    faixa: function (root, centralUrl) { var go = function () { load(function (s) { faixa(root, s, centralUrl); }); }; go(); setInterval(go, 60000); document.addEventListener('visibilitychange', function () { if (!document.hidden) go(); }); },
    central: function (root, chips) {
      var cidade = '', snap = null;
      var draw = function () { central(root, snap, cidade); };
      chips.addEventListener('click', function (e) { var b = e.target.closest('button'); if (!b) return; cidade = b.dataset.c; chips.querySelectorAll('button').forEach(function (x) { x.setAttribute('aria-pressed', x === b); }); draw(); });
      var go = function () { load(function (s) { snap = s; draw(); }); }; go(); setInterval(go, 60000); document.addEventListener('visibilitychange', function () { if (!document.hidden) go(); });
    }
  };
})();
