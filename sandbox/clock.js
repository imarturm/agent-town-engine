// Runs before a page's own scripts. The page's clock moves only when it is told to: it stands still while an agent thinks, and the same keys at
// the same moments give the same game again. Chance is drawn from a fixed seed for the same reason.
(() => {
  const wait = setTimeout.bind(window), paint = requestAnimationFrame.bind(window), D = Date, START = D.UTC(2026, 0, 1, 12), soon = new MessageChannel(), after = [];
  soon.port1.onmessage = () => after.shift()();
  const breathe = () => new Promise(r => { after.push(r); soon.port2.postMessage(0); });
  let now = 0, last = 0, seed = 1; const timers = new Map(), frames = new Map(), put = (o, k, value) => Object.defineProperty(o, k, { value, configurable: true, writable: true });
  class Then extends D { constructor(...a) { a.length ? super(...a) : super(START + now); } static now() { return Math.floor(START + now); } }
  put(window, 'Date', new Proxy(Then, { apply: () => new Then().toString() }));
  put(performance, 'now', () => now);
  put(Math, 'random', () => { seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; });
  const later = every => (f, ms = 0, ...a) => { ms = Math.max(1, Number(ms) || 0); timers.set(++last, { f, a, at: now + ms, every: every && ms }); return last; }, forget = id => { timers.delete(id); };
  put(window, 'setTimeout', later(false)); put(window, 'setInterval', later(true)); put(window, 'clearTimeout', forget); put(window, 'clearInterval', forget);
  put(window, 'requestAnimationFrame', f => { frames.set(++last, f); return last; }); put(window, 'cancelAnimationFrame', id => { frames.delete(id); });
  put(window, 'requestIdleCallback', f => window.setTimeout(() => f({ didTimeout: false, timeRemaining: () => 10 }), 1)); put(window, 'cancelIdleCallback', forget);
  const call = (f, ...a) => { try { typeof f === 'function' ? f.apply(window, a) : (0, eval)(String(f)); } catch (e) { reportError(e); } };
  /** Lets `ms` of the page's time pass, sixty frames a second. Gives back how much did before `most` real milliseconds were over. pace(now), if given, is waited for after every frame: a replay keeps time with it. */
  const go = async (ms, most, pace) => {
    const from = now, end = now + ms, stop = D.now() + most;
    for (let n = 1; now < end - .001 && D.now() < stop; n++) {
      const next = Math.min(end, now + 1000 / 60);
      for (let i = 0; i < 5000; i++) {
        let id = 0, t = null; for (const [k, x] of timers) if (x.at <= next && (!t || x.at < t.at)) { id = k; t = x; }
        if (!t) break;
        now = Math.max(now, t.at); if (t.every) t.at += t.every; else timers.delete(id);
        call(t.f, ...t.a);
      }
      const d = next - now; now = next;
      for (const a of document.getAnimations()) { if (a.playState === 'running') a.pause(); if (a.playState === 'paused' && !a.held_) { const t = a.effect && a.effect.getComputedTiming().endTime; a.currentTime = Math.min(t || 0, (a.currentTime || 0) + Math.max(d, 1000 / 60)); if (a.currentTime >= t) a.finish(); } }
      const due = [...frames.values()]; frames.clear(); for (const f of due) call(f, now);
      await breathe(); if (pace) await pace(now); else if (n % 8 === 0) await new Promise(paint);
    }
    if (!pace) { await new Promise(paint); await new Promise(paint); }      // for a picture that is taken next
    return now - from;
  };
  /** Waits, in real time, until the page has everything it loads by itself: pictures, fonts, models. Else its first moments would depend on how fast the computer is. */
  const still = async most => {
    const end = D.now() + most; let changes = 0, seen = -1, calm = 0; const watch = new MutationObserver(xs => { changes += xs.length; }); watch.observe(document, { childList: true, subtree: true, attributes: true, characterData: true });
    while (calm < 5 && D.now() < end) {
      const n = last + changes, loads = document.fonts.status === 'loading' || [...document.images].some(i => !i.complete && i.loading !== 'lazy');
      calm = n === seen && !loads ? calm + 1 : 0; seen = n; await new Promise(r => wait(r, 50));
    }
    watch.disconnect();
  };
  Object.defineProperty(window, '__go', { value: go }); Object.defineProperty(window, '__still', { value: still });
})();
