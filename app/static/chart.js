/* Biểu đồ xu hướng (SVG thuần, không phụ thuộc thư viện ngoài).
   Dữ liệu: window.TREND = [{key,label,unit,digits,points:[{t,v}],forecast,forecast_date,fitted_last,band,trend}] */
(function () {
  var NS = 'http://www.w3.org/2000/svg';
  function el(tag, attrs, text) {
    var e = document.createElementNS(NS, tag);
    for (var k in attrs) e.setAttribute(k, attrs[k]);
    if (text != null) e.textContent = text;
    return e;
  }
  function fmt(v, d) { return v.toFixed(d).replace('.', ','); }
  function dmy(s) { var p = s.split('-'); return p[2] + '/' + p[1] + '/' + p[0].slice(2); }

  function draw(box, it) {
    var W = 340, H = 150, L = 38, R = 12, T = 10, B = 24;
    var pts = it.points.map(function (p) { return { x: Date.parse(p.t), y: p.v, t: p.t }; });
    var hasFc = it.forecast != null;
    var xs = pts.map(function (p) { return p.x; }), ys = pts.map(function (p) { return p.y; });
    var fx = hasFc ? Date.parse(it.forecast_date) : null;
    if (hasFc) { xs.push(fx); ys.push(it.forecast, it.fitted_last); }
    var thr = it.key === 'p_cvd' ? [30, 50] : [];
    var x0 = Math.min.apply(null, xs), x1 = Math.max.apply(null, xs);
    var y0 = Math.min.apply(null, ys), y1 = Math.max.apply(null, ys);
    if (it.key === 'p_cvd') { y0 = 0; y1 = Math.max(60, y1); }
    var flat = (y1 - y0) < 1e-6 * Math.max(1, Math.abs(y1));
    var pad = flat ? (Math.abs(y1) * 0.1 || 1) : (y1 - y0) * 0.15;
    var nonneg = y0 >= 0;
    if (it.key !== 'p_cvd') { y0 -= pad; y1 += pad; if (nonneg && y0 < 0) y0 = 0; }
    if (x1 === x0) { x0 -= 864e5; x1 += 864e5; }
    function X(x) { return L + (x - x0) / (x1 - x0) * (W - L - R); }
    function Y(y) { return T + (1 - (y - y0) / (y1 - y0)) * (H - T - B); }

    var svg = el('svg', { viewBox: '0 0 ' + W + ' ' + H, role: 'img', 'aria-label': 'Xu hướng ' + it.label });
    [y0, (y0 + y1) / 2, y1].forEach(function (v) {
      svg.appendChild(el('line', { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: '#e3eae8', 'stroke-width': 1 }));
      svg.appendChild(el('text', { x: L - 5, y: Y(v) + 3.5, 'text-anchor': 'end', 'font-size': 10, fill: '#5a6d72' }, fmt(v, it.digits)));
    });
    thr.forEach(function (v) {
      if (v < y0 || v > y1) return;
      svg.appendChild(el('line', { x1: L, x2: W - R, y1: Y(v), y2: Y(v), stroke: v === 50 ? '#b3261e' : '#c98a00', 'stroke-width': 1, 'stroke-dasharray': '2 3' }));
    });
    if (pts.length > 1) {
      var d = pts.map(function (p, i) { return (i ? 'L' : 'M') + X(p.x).toFixed(1) + ' ' + Y(p.y).toFixed(1); }).join(' ');
      svg.appendChild(el('path', { d: d, fill: 'none', stroke: '#0e5a62', 'stroke-width': 2, 'stroke-linejoin': 'round' }));
    }
    if (hasFc) {
      var last = pts[pts.length - 1], col = it.trend === 'worse' ? '#b3261e' : (it.trend === 'better' ? '#1c7448' : '#5a6d72');
      svg.appendChild(el('line', { x1: X(last.x), y1: Y(it.fitted_last), x2: X(fx), y2: Y(it.forecast), stroke: col, 'stroke-width': 2, 'stroke-dasharray': '5 4' }));
      if (it.band) svg.appendChild(el('line', { x1: X(fx), x2: X(fx), y1: Y(Math.min(y1, it.forecast + it.band)), y2: Y(Math.max(y0, it.forecast - it.band)), stroke: col, 'stroke-width': 1.5, opacity: .5 }));
      var c = el('circle', { cx: X(fx), cy: Y(it.forecast), r: 4, fill: '#fff', stroke: col, 'stroke-width': 2 });
      c.appendChild(el('title', {}, 'Dự báo ' + dmy(it.forecast_date) + ': ' + fmt(it.forecast, it.digits) + ' ' + it.unit));
      svg.appendChild(c);
      svg.appendChild(el('text', { x: X(fx), y: H - 7, 'text-anchor': 'end', 'font-size': 10, fill: col }, 'dự báo ' + dmy(it.forecast_date)));
    }
    pts.forEach(function (p) {
      var c = el('circle', { cx: X(p.x), cy: Y(p.y), r: 3.5, fill: '#0e5a62', stroke: '#fff', 'stroke-width': 1.5 });
      c.appendChild(el('title', {}, dmy(p.t) + ': ' + fmt(p.y, it.digits) + ' ' + it.unit));
      svg.appendChild(c);
    });
    svg.appendChild(el('text', { x: L, y: H - 7, 'font-size': 10, fill: '#5a6d72' }, dmy(pts[0].t)));
    if (!hasFc && pts.length > 1)
      svg.appendChild(el('text', { x: W - R, y: H - 7, 'text-anchor': 'end', 'font-size': 10, fill: '#5a6d72' }, dmy(pts[pts.length - 1].t)));
    box.appendChild(svg);
  }

  (window.TREND || []).forEach(function (it) {
    var box = document.querySelector('[data-chart="' + it.key + '"]');
    if (box && it.points.length) draw(box, it);
  });
})();
