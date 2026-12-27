const $ = (s) => document.querySelector(s);
document.querySelectorAll('[data-open]').forEach((b) => b.addEventListener('click', () => $('#' + b.dataset.open).showModal()));
document.querySelectorAll('[data-confirm]').forEach((f) => f.addEventListener('submit', (e) => { if (!confirm(f.dataset.confirm)) e.preventDefault(); }));

const naira = (n) => '₦' + n.toLocaleString('en-NG');
const store = (k, v) => { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch { return null; } };

const add = $('#add');
if (add) {
  const on = $('#custom-on');
  const show = (view) => {
    document.querySelectorAll('.view').forEach((v) => { v.hidden = !v.classList.contains(view); });
    document.querySelectorAll('[data-view]').forEach((b) => b.setAttribute('aria-pressed', b.dataset.view === view));
  };
  document.querySelectorAll('[data-view]').forEach((b) => b.addEventListener('click', () => show(b.dataset.view)));
  const update = () => {
    let fee = 0;
    if (on) {
      $('#custom-fields').hidden = $('#fonts').hidden = !on.checked;
      add.custom_name.disabled = add.custom_number.disabled = !on.checked;  // off means not sent
      const name = on.checked ? add.custom_name.value.trim().toUpperCase() : '';
      const number = on.checked ? add.custom_number.value.replace(/\D/g, '') : '';
      $('#pv-name').textContent = name;
      $('#pv-num').textContent = number;
      if (name || number) fee = Number(add.dataset.fee);
    }
    if ($('#add-total')) $('#add-total').textContent = naira(Number(add.dataset.price) + fee);
  };
  if (on) on.addEventListener('change', () => { update(); show(on.checked ? 'back' : 'front'); });
  add.addEventListener('change', (e) => {
    if (e.target.name !== 'custom_font') return;
    document.querySelector('.print').setAttribute('class', 'print font-' + e.target.value);
    show('back');
  });
  add.addEventListener('input', (e) => { update(); if (e.target.name && e.target.name.startsWith('custom_')) show('back'); });
  const last = store('size');  // remember the shopper's size on their own phone
  const same = [...add.querySelectorAll('[name=size]')].find((r) => r.value === last);
  if (same) same.checked = true;
  update();
  add.addEventListener('submit', async (e) => {
    e.preventDefault();
    const out = $('#added');
    try {
      const data = new FormData(add);
      const r = await fetch(add.action, { method: 'POST', body: data, headers: { 'x-fetch': '1' } });
      if (!r.ok) throw new Error(await r.text());
      const { count } = await r.json();
      store('size', data.get('size'));
      $('#count').textContent = count;
      $('#count').hidden = false;
      $('#count').classList.remove('pop');
      void $('#count').offsetWidth;
      $('#count').classList.add('pop');
      out.innerHTML = '✓ Added. <a class="btn ghost block" href="/bag">Checkout</a>';
    } catch (err) {
      out.textContent = '⚠ ' + (err.message || 'Could not add. Check your connection.');
    }
  });
}

// continent and league pickers: everything is already on the page, so nothing reloads
const picker = (root) => {
  const carousel = root.querySelector('.carousel');
  const teams = [...root.querySelectorAll('.team')];
  const thumbs = [...root.querySelectorAll('.strip a')];
  const n = teams.length;
  let at = Number(carousel.dataset.at);
  const remember = () => history.replaceState(null, '', thumbs[at].href);  // Back returns to the same team
  const move = (to) => {
    at = (to + n) % n;
    teams.forEach((t, i) => {
      t.classList.toggle('cur', i === at);
      t.classList.toggle('next', i !== at && i === (at + 1) % n);
      t.classList.toggle('prev', n > 2 && i === (at - 1 + n) % n);
    });
    thumbs.forEach((t, i) => (i === at ? t.setAttribute('aria-current', 'true') : t.removeAttribute('aria-current')));
    const strip = root.querySelector('.strip');  // scroll only the strip, never the page
    strip.scrollTo({ left: thumbs[at].offsetLeft - strip.clientWidth / 2 + thumbs[at].offsetWidth / 2, behavior: 'smooth' });
    remember();
  };
  carousel.querySelectorAll('[data-step]').forEach((a) => a.addEventListener('click', (e) => { e.preventDefault(); move(at + Number(a.dataset.step)); }));
  thumbs.forEach((a) => a.addEventListener('click', (e) => { e.preventDefault(); move(Number(a.dataset.index)); }));
  teams.forEach((t, i) => t.querySelector('.pick').addEventListener('click', (e) => {
    e.preventDefault();
    const go = e.currentTarget.dataset.go;
    if (i !== at) move(i); else if (go) location.href = go;  // first tap selects, second opens
  }));
  let x = null;
  carousel.addEventListener('touchstart', (e) => { x = e.touches[0].clientX; }, { passive: true });
  carousel.addEventListener('touchend', (e) => {
    const d = e.changedTouches[0].clientX - x;
    if (Math.abs(d) > 50) move(at + (d < 0 ? 1 : -1));
  });
  return { root, step: (d) => move(at + d), remember };
};
const sections = [...document.querySelectorAll('.mode-panel')].map((el) => {
  const sets = [...el.querySelectorAll('.panelset')].map(picker);
  const tabs = [...el.querySelectorAll('[data-group]')];
  let open = Math.max(0, sets.findIndex((s) => !s.root.hidden));
  tabs.forEach((tab, i) => tab.addEventListener('click', (e) => {
    e.preventDefault();
    if (i === open) return;
    sets[open].root.hidden = true;
    open = i;
    sets[open].root.hidden = false;
    tabs.forEach((t, j) => (j === i ? t.setAttribute('aria-current', 'page') : t.removeAttribute('aria-current')));
    tab.scrollIntoView({ block: 'nearest', inline: 'center', behavior: 'smooth' });
    sets[open].remember();
  }));
  return { el, current: () => sets[open] };
});
if (sections.length) {
  const modes = [...document.querySelectorAll('[data-mode]')];
  modes.forEach((mode) => mode.addEventListener('click', (e) => {
    e.preventDefault();
    sections.forEach((s) => { s.el.hidden = s.el.dataset.section !== mode.dataset.mode; });
    modes.forEach((m) => (m === mode ? m.setAttribute('aria-current', 'page') : m.removeAttribute('aria-current')));
    sections.find((s) => !s.el.hidden).current().remember();
  }));
  document.addEventListener('keydown', (e) => {
    const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
    if (step) sections.find((s) => !s.el.hidden).current().step(step);
  });
}

const team = $('#team');
if (team) {
  const sync = () => { const fresh = team.value === '__new'; $('#new-team').hidden = !fresh; team.required = !fresh; };
  team.addEventListener('change', sync);
  sync();
}
document.querySelectorAll('[data-copy]').forEach((b) => b.addEventListener('click', async () => {
  try { await navigator.clipboard.writeText(b.dataset.copy); b.textContent = 'Copied'; } catch { /* the number is on screen */ }
}));

const checkout = $('#checkout');
if (checkout) {
  const email = $('#email-field');
  const sync = () => {
    const chosen = checkout.querySelector('[name=delivery_method]:checked');
    const fee = Number(chosen.dataset.fee);
    $('#fee').textContent = naira(fee);
    $('#total').textContent = naira(Number($('#total').dataset.base) + fee);
    if (email) {  // only online payment needs it
      const online = checkout.querySelector('[name=payment_method]:checked')?.value === 'online';
      email.hidden = !online;
      email.querySelector('input').required = online;
    }
  };
  checkout.addEventListener('change', sync);
  sync();
  checkout.addEventListener('submit', () => { checkout.querySelector('button.btn').disabled = true; });
}

const clock = $('.count');
if (clock) {
  const end = new Date(clock.dataset.deadline);
  const tick = () => {
    const s = Math.max(0, Math.floor((end - Date.now()) / 1000));
    if (!s) { clock.textContent = 'This batch has closed.'; return; }
    clock.textContent = `${Math.floor(s / 86400)}d ${Math.floor(s / 3600) % 24}h ${Math.floor(s / 60) % 60}m ${s % 60}s left`;
    setTimeout(tick, 1000);
  };
  tick();
}

// size guide units
document.querySelectorAll('[data-unit]').forEach((b) => b.addEventListener('click', () => {
  const inches = b.dataset.unit === 'in';
  document.querySelectorAll('[data-unit]').forEach((x) => x.setAttribute('aria-pressed', x === b));
  document.querySelectorAll('td[data-cm]').forEach((td) => {
    const text = td.dataset.cm;
    td.textContent = !text ? '–' : inches ? text.replace(/cm/gi, '').replace(/\d+(\.\d+)?/g, (n) => (n / 2.54).toFixed(1)).trim() : text;
  });
}));

// "just ordered": one real paid order at a time, until closed
const bought = $('.bought');
if (bought && !sessionStorage.getItem('bought-closed')) {
  const items = [...bought.querySelectorAll('a')];
  let i = 0;
  const next = () => {
    if (bought.dataset.closed || i >= items.length) { bought.hidden = true; return; }
    items.forEach((a, k) => { a.hidden = k !== i; });
    bought.hidden = false;
    i += 1;
    setTimeout(() => { bought.hidden = true; setTimeout(next, 12000); }, 6000);
  };
  setTimeout(next, 4000);
  bought.querySelector('button').addEventListener('click', () => {
    bought.dataset.closed = '1';
    bought.hidden = true;
    try { sessionStorage.setItem('bought-closed', '1'); } catch { /* closed for this page at least */ }
  });
}
