/* Cập nhật trực tiếp trang đầu: hỏi máy chủ mỗi 15 s xem có thông báo mới (phiên vừa đồng bộ xong) không.
   - Trang có [data-feed]: chèn thông báo mới lên đầu danh sách.
   - Trang có [data-watch] (trang người bệnh): hiện thông báo nổi kèm nút tải lại. */
(function () {
  var feed = document.querySelector('[data-feed]');
  var watch = document.querySelector('[data-watch]');
  var holder = feed || watch;
  var toast = document.getElementById('toast');
  var after = holder ? parseInt(holder.getAttribute('data-after') || '0', 10) : 0;
  var INTERVAL = 15000;

  function showToast(html) {
    if (!toast) return;
    toast.innerHTML = html;
    toast.hidden = false;
    clearTimeout(showToast.t);
    showToast.t = setTimeout(function () { toast.hidden = true; }, 20000);
  }

  function bindAck(root) {
    (root || document).querySelectorAll('form[data-ack]').forEach(function (f) {
      if (f._bound) return;
      f._bound = true;
      f.addEventListener('submit', function (e) {
        e.preventDefault();
        fetch(f.action, { method: 'POST', body: new FormData(f), headers: { 'X-Requested-With': 'fetch' }, credentials: 'same-origin' })
          .then(function (r) {
            if (!r.ok) throw new Error();
            var card = f.closest('.notif');
            if (feed && card) { card.remove(); updateCount(-1); } else if (card) { card.classList.add('acked'); f.remove(); }
          }).catch(function () { f.submit(); });
      });
    });
  }

  function updateCount(delta, absolute) {
    var b = document.querySelector('[data-unacked]');
    if (!b) return;
    var n = absolute != null ? absolute : Math.max(0, parseInt(b.textContent, 10) + delta);
    b.textContent = n;
    b.className = 'badge ' + (n ? 'red' : 'grey');
    var empty = document.querySelector('.empty-note');
    if (empty) empty.hidden = !!(feed && feed.querySelector('.notif'));
  }

  function updateSync(st) {
    var el = document.querySelector('[data-sync]');
    if (!el || !st) return;
    var t = new Date(st.at);
    var hh = function (x) { return (x < 10 ? '0' : '') + x; };
    var time = hh(t.getHours()) + ':' + hh(t.getMinutes()) + ':' + hh(t.getSeconds());
    el.classList.toggle('bad', !st.ok);
    el.textContent = st.ok ? 'Đồng bộ Google Sheet lúc ' + time + (watch ? '' : ' · ' + st.n_sessions + ' phiên trên sheet')
                           : 'Đồng bộ lỗi lúc ' + time + ': ' + st.error;
  }

  function poll() {
    if (document.hidden) return;
    fetch('/thong-bao/poll?after=' + after + (watch ? '&compact=1' : ''), { credentials: 'same-origin', headers: { 'Accept': 'application/json' } })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (d) {
        if (!d) return;
        updateSync(d.sync);
        if (!d.items) return;
        after = d.max_id;
        if (feed) {
          var tmp = document.createElement('div');
          tmp.innerHTML = d.html;
          var cards = Array.prototype.slice.call(tmp.children);
          cards.reverse().forEach(function (c) { c.classList.add('fresh'); feed.insertBefore(c, feed.firstChild); });
          bindAck(feed);
          updateCount(0, d.unacked);
          showToast('Có ' + d.items + ' kết quả đo mới vừa được phân tích. <a href="#notif-panel">Xem</a>');
        } else {
          showToast('Có kết quả đo mới. <a href="' + location.pathname + '">Tải lại trang</a>');
        }
      }).catch(function () {});
  }

  bindAck(document);
  if (holder || document.querySelector('[data-sync]')) {
    setInterval(poll, INTERVAL);
    document.addEventListener('visibilitychange', function () { if (!document.hidden) poll(); });
  }
})();
