const $ = (s) => document.querySelector(s);
const burger = $('.burger');
if (burger) burger.addEventListener('click', () => {
  const open = $('#menu').classList.toggle('open');
  burger.setAttribute('aria-expanded', open);
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && burger) { $('#menu').classList.remove('open'); burger.setAttribute('aria-expanded', false); }
});
document.querySelectorAll('[data-photo]').forEach((b) => b.addEventListener('click', () => { $('#main-photo').src = b.dataset.photo; }));
document.querySelectorAll('[data-open]').forEach((b) => b.addEventListener('click', () => $('#' + b.dataset.open).showModal()));
document.querySelectorAll('[data-confirm]').forEach((f) => f.addEventListener('submit', (e) => { if (!confirm(f.dataset.confirm)) e.preventDefault(); }));

const add = $('#add');
if (add) {
  add.addEventListener('input', () => {
    if (!$('#pv-name')) return;
    $('#pv-name').textContent = add.custom_name.value.toUpperCase() || 'YOUR NAME';
    $('#pv-num').textContent = add.custom_number.value.replace(/\D/g, '') || '10';
  });
  add.addEventListener('submit', async (e) => {
    e.preventDefault();
    const out = $('#added');
    try {
      const r = await fetch(add.action, { method: 'POST', body: new FormData(add), headers: { 'x-fetch': '1' } });
      if (!r.ok) throw new Error(await r.text());
      const { count } = await r.json();
      $('#count').textContent = count;
      $('#count').hidden = false;
      $('#count').classList.remove('pop');
      void $('#count').offsetWidth;
      $('#count').classList.add('pop');
      out.innerHTML = '✓ Added to your bag. <a href="/bag">View bag</a>';
    } catch (err) {
      out.textContent = '⚠ ' + (err.message || 'Could not add. Check your connection.');
    }
  });
}

const checkout = $('#checkout');
if (checkout) {
  const naira = (n) => '₦' + n.toLocaleString('en-NG');
  checkout.addEventListener('change', (e) => {
    if (e.target.name !== 'delivery_method') return;
    const fee = Number(e.target.dataset.fee);
    $('#fee').textContent = naira(fee);
    $('#total').textContent = naira(Number($('#total').dataset.base) + fee);
  });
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
