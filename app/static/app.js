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
      $('#custom-panel').hidden = !on.checked;
      add.custom_name.disabled = add.custom_number.disabled = !on.checked;  // off means not sent
      const name = on.checked ? add.custom_name.value.trim().toUpperCase() : '';
      const number = on.checked ? add.custom_number.value.replace(/\D/g, '') : '';
      $('#pv-name').textContent = name;
      if (name.length > 8) $('#pv-name').setAttribute('textLength', '46'); else $('#pv-name').removeAttribute('textLength');
      $('#pv-name').setAttribute('lengthAdjust', 'spacingAndGlyphs');
      $('#pv-num').textContent = number;
      if (name || number) fee = Number(add.dataset.fee);
    }
    if ($('#add-total')) $('#add-total').textContent = naira(Number(add.dataset.price) + fee);
  };
  if (on) on.addEventListener('change', update);
  add.addEventListener('change', (e) => {
    if (e.target.name === 'custom_font') $('.print').setAttribute('class', 'print font-' + e.target.value);
  });
  add.addEventListener('input', update);
  const fill = (name, number) => { add.custom_name.value = name; add.custom_number.value = number; update(); };
  $('#player')?.addEventListener('change', (e) => fill(...(e.target.value || '|').split('|')));
  $('#clear-print')?.addEventListener('click', () => { if ($('#player')) $('#player').value = ''; fill('', ''); });
  document.querySelectorAll('[data-mode-name]').forEach((b) => b.addEventListener('click', () => {
    const player = b.dataset.modeName === 'player';
    document.querySelectorAll('[data-mode-name]').forEach((x) => x.setAttribute('aria-pressed', x === b));
    $('#player-pick').hidden = !player;
    $('#custom-fields').hidden = player;
    if (!player) add.custom_name.focus();
  }));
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
    $('#total').textContent = naira(Number($('#total').dataset.base) - Number($('#total').dataset.off || 0) + fee);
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

// dropdown in front of a text box: pick a common answer, or "Other" to type one
document.querySelectorAll('input[data-pick]').forEach((input) => {
  const select = document.createElement('select');
  select.setAttribute('aria-label', input.closest('label')?.firstChild?.textContent.trim() || input.name);
  const add = (value, label) => select.add(new Option(label, value));
  input.dataset.pick.split(';').filter(Boolean).forEach((item) => { const [v, l] = item.split('|'); add(v, l ?? v); });
  const values = [...select.options].map((o) => o.value);
  if (input.value && !values.includes(input.value)) add(input.value, input.value);
  if (!input.value && input.required) select.insertBefore(new Option('Choose…', ''), select.firstChild);
  add('__other', 'Other…');
  select.value = input.value;
  select.required = input.required;
  input.hidden = true;
  input.required = false;
  input.before(select);
  select.addEventListener('change', () => {
    const other = select.value === '__other';
    input.hidden = !other;
    input.required = other && select.required;
    input.value = other ? '' : select.value;
    if (other) input.focus();
  });
});

document.querySelectorAll('[data-jump]').forEach((s) => s.addEventListener('change', () => { if (s.value) location.href = s.value; }));

// show the chosen photo straight away
document.querySelectorAll('.admin input[type=file]:not([multiple])').forEach((f) => f.addEventListener('change', () => {
  let img = f.nextElementSibling;
  if (!img?.matches('img.preview')) { img = document.createElement('img'); img.className = 'thumb preview'; img.alt = 'Chosen photo'; f.after(img); }
  if (f.files[0]) img.src = URL.createObjectURL(f.files[0]);
}));

// ready-made customer messages
const ready = $('#ready');
if (ready) ready.addEventListener('change', () => { if (ready.value) ready.form.public_update.value = ready.value; });

// group buy: choose how long it stays open
const length = $('#length');
if (length) {
  const form = length.form;
  const stamp = (d) => new Date(d - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  const nigeria = () => new Date(Date.now() + (new Date().getTimezoneOffset() + 60) * 60000);
  length.addEventListener('change', () => {
    if (!length.value) return;
    if (!form.opens_at.value) form.opens_at.value = stamp(nigeria());
    const end = new Date(form.opens_at.value);
    end.setDate(end.getDate() + Number(length.value));
    form.closes_at.value = stamp(end);
  });
}
const all = $('#pick-all');
if (all) all.addEventListener('change', () => document.querySelectorAll('[name=products]').forEach((b) => { b.checked = all.checked; }));
const off = $('#discount');
if (off) off.addEventListener('change', () => document.querySelectorAll('input[data-normal]').forEach((i) => {
  i.value = off.value === '' ? '' : Math.max(1, Number(i.dataset.normal) - Number(off.value));
}));

// referral code: show the saving straight away
const ref = $('#ref');
if (ref) {
  const note = $('#ref-note');
  const show = (off, text, good) => {
    const total = $('#total');
    total.dataset.off = off;
    $('#off').textContent = '−' + naira(off);
    $('#off-line').hidden = !off;
    total.textContent = naira(Number(total.dataset.base) - off + Number(document.querySelector('[name=delivery_method]:checked')?.dataset.fee || 0));
    note.textContent = text;
    note.className = good ? 'ok' : 'bad';
  };
  const apply = async () => {
    if (!ref.value.trim()) return show(0, '', true);
    try {
      const reply = await fetch('/referral?code=' + encodeURIComponent(ref.value));
      const data = await reply.json();
      show(data.discount || 0, data.ok ? 'Code applied.' : data.message || data.detail || 'Try again shortly.', data.ok);
    } catch {
      show(0, 'Could not check the code. It will be checked when you order.', false);
    }
  };
  $('#ref-apply').addEventListener('click', apply);
  ref.addEventListener('change', apply);
  ref.addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); apply(); } });
}

document.querySelectorAll('[data-select]').forEach((i) => i.addEventListener('focus', () => i.select()));

// news: filter by club, and pick up new headlines while the page stays open
const newsList = $('#news-list');
if (newsList) {
  const club = $('#news-club');
  const filter = () => { newsList.querySelectorAll('li').forEach((li) => { li.hidden = !!club?.value && !li.textContent.toLowerCase().includes(club.value.toLowerCase()); }); newsList.querySelectorAll('.topic').forEach((t) => { t.hidden = !t.querySelector('li:not([hidden])'); }); }
  club?.addEventListener('change', filter);
  setInterval(async () => {
    if (document.hidden) return;
    try {
      const page = new DOMParser().parseFromString(await (await fetch('/news')).text(), 'text/html');
      const fresh = page.querySelector('#news-list');
      if (fresh?.querySelector('li')) { newsList.replaceChildren(...fresh.children); filter(); }
    } catch { /* keep what is on screen */ }
  }, 5 * 60 * 1000);
}

// find your size: a rough guide from height, weight and preferred fit
const finder = $('.finder-box');
if (finder) {
  const order = ['XS', 'S', 'M', 'L', 'XL', 'XXL'];
  const stocked = finder.dataset.sizes.split(',');
  let pick = '';
  finder.addEventListener('change', () => {
    const height = Number($('#fs-height').value);
    const weight = $('#fs-weight').value;
    if (!height || weight === '') return;
    let at = Number(weight) + (height >= 190 ? 1 : 0) + Number($('#fs-fit').value);
    at = Math.min(order.length - 1, Math.max(0, at));
    pick = order[at];
    const ok = stocked.includes(pick);
    $('#fs-result').textContent = ok ? `We suggest size ${pick}.` : `We'd suggest ${pick}, which this jersey doesn't come in.`;
    $('#fs-use').hidden = !ok;
  });
  $('#fs-use').addEventListener('click', () => {
    const radio = [...document.querySelectorAll('[name=size]')].find((r) => r.value === pick);
    if (radio) radio.checked = true;
    $('#guide').close();
  });
}

// home page headlines, one at a time
const slider = $('#slider');
if (slider) {
  const count = slider.children.length;
  const at = () => Math.round(slider.scrollLeft / slider.clientWidth);
  const go = (i) => slider.scrollTo({ left: ((i + count) % count) * slider.clientWidth, behavior: 'smooth' });
  document.querySelectorAll('[data-slide]').forEach((b) => b.addEventListener('click', () => go(at() + Number(b.dataset.slide))));
  slider.addEventListener('scroll', () => { $('#slide-at').textContent = `${at() + 1} / ${count}`; }, { passive: true });
  let held = 0;
  ['pointerdown', 'touchstart', 'focusin', 'wheel'].forEach((k) => slider.parentElement.addEventListener(k, () => { held = Date.now(); }, { passive: true }));
  if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
    setInterval(() => { if (!document.hidden && Date.now() - held > 12000) go(at() + 1); }, 5000);
  }
}
