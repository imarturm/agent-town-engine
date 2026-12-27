// Lets a page load the files of its workspace by their path, as from a web server: fetch, XMLHttpRequest, and the src of images, sounds, films and workers.
(() => {
  const here = '/*AT*/', kinds = { js: 'text/javascript', mjs: 'text/javascript', css: 'text/css', json: 'application/json', gltf: 'model/gltf+json', svg: 'image/svg+xml', html: 'text/html' }, made = {};
  const tidy = p => { const out = []; for (const x of p.split('/')) if (x === '..') out.pop(); else if (x && x !== '.') out.push(x); return out.join('/'); };
  const name = u => {
    let s = String(u && u.url || u); if (/^(data|blob):/.test(s)) return null;
    try { s = new URL(s, 'http://page/' + (here && here + '/')); if (s.host !== 'page' && s.host !== location.host) return null; s = decodeURIComponent(s.pathname); } catch { return null; }
    for (const p of [tidy(s), tidy(here + '/' + s)]) if (Object.hasOwn(files, p)) return p;
    return null;
  };
  const at = u => {
    const n = name(u); if (n === null) return u;
    if (made[n]) return made[n];
    const v = files[n]; let b;
    if (/^data:[^,]{0,100};base64,/.test(v)) { const raw = atob(v.slice(v.indexOf(',') + 1)), a = new Uint8Array(raw.length); for (let i = 0; i < raw.length; i++) a[i] = raw.charCodeAt(i); b = new Blob([a], { type: v.slice(5, v.indexOf(';')) }); }
    else b = new Blob([v], { type: kinds[n.split('.').pop().toLowerCase()] || 'text/plain' });
    return made[n] = URL.createObjectURL(b);
  };
  const get = window.fetch, Ask = window.Request, open = XMLHttpRequest.prototype.open;
  window.fetch = (u, o) => get(u instanceof Ask ? u : at(u), o);
  window.Request = class extends Ask { constructor(u, o) { super(u instanceof Ask ? u : at(u), o); } };
  XMLHttpRequest.prototype.open = function (m, u, ...more) { return open.call(this, m, at(u), ...more); };
  for (const K of [HTMLImageElement, HTMLMediaElement, HTMLSourceElement, HTMLScriptElement]) {
    const d = Object.getOwnPropertyDescriptor(K.prototype, 'src'); Object.defineProperty(K.prototype, 'src', { ...d, set(v) { d.set.call(this, at(v)); } });
  }
  const put = Element.prototype.setAttribute; Element.prototype.setAttribute = function (k, v) { return put.call(this, k, /^(src|poster)$/i.test(k) ? at(v) : v); };
  const Font = window.FontFace; if (Font) window.FontFace = class extends Font { constructor(f, s, o) { super(f, typeof s === 'string' ? s.replace(/url\((["']?)([^"')]+)\1\)/g, (m, q, u) => `url(${at(u)})`) : s, o); } };
  for (const k of ['Worker', 'Audio']) { const K = window[k]; if (K) window[k] = class extends K { constructor(u, ...more) { super(...(u === undefined ? [] : [at(u), ...more])); } }; }
})();
