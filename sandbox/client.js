// What a page has when its agents wrote a server.py: connect(). The same words go to the same server, whether agents play in their browser (browser.py) or people on the site (model_experiments/web/link.js).
(() => {
  const out = window.__link ? s => window.__link(s) : s => parent.postMessage({ link: s }, '*'); let one = null;
  const come = s => {
    const m = JSON.parse(s); if (!one) return; if (m.player) { one.player = m.player; one.open = true; if (one.onopen) one.onopen(m.player); }
    else if ('data' in m) { if (one.onmessage) one.onmessage(m.data); } else if (m.closed) { one.open = false; if (one.onclose) one.onclose(m.closed); }
  };
  Object.defineProperty(window, '__come', { value: come });
  addEventListener('message', e => { if (!window.__link && e.source === parent && e.data && typeof e.data.link === 'string') { e.stopImmediatePropagation(); come(e.data.link); } });
  window.connect = () => { if (!one) { one = { player: null, open: false, onopen: null, onmessage: null, onclose: null, send: data => out(JSON.stringify({ data })) }; out('{"join":1}'); } return one; };
})();
