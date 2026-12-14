const cart = new Map();
const orderChannel = 'BroadcastChannel' in window ? new BroadcastChannel('lavka-orders') : null;
const money = value => `${Number(value).toFixed(2)} €`;
const escapeHtml = value => String(value).replace(/[&<>"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}[ch]));
const cartStorageKey = 'lavka-cart-v1';

function saveCart() {
  sessionStorage.setItem(cartStorageKey, JSON.stringify([...cart.values()]));
}

function restoreCart() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(cartStorageKey) || '[]');
    if (Array.isArray(saved)) saved.forEach(item => cart.set(Number(item.id), {...item, id:Number(item.id), quantity:Number(item.quantity)}));
  } catch (_error) {
    sessionStorage.removeItem(cartStorageKey);
  }
}

function renderCart() {
  const items = [...cart.values()];
  const totalCount = items.reduce((sum, item) => sum + item.quantity, 0);
  const total = items.reduce((sum, item) => sum + item.price * item.quantity, 0);
  document.querySelector('#cart-count').textContent = totalCount;
  document.querySelector('#cart-total').textContent = money(total);
  const container = document.querySelector('#cart-items');
  if (!items.length) {
    container.innerHTML = '<div class="empty-cart">Количката е празна.<br>Добави нещо вкусно!</div>';
    saveCart();
    return;
  }
  container.innerHTML = items.map(item => `<div class="cart-line"><div><strong>${escapeHtml(item.name)}</strong><small>${money(item.price)} × ${item.quantity}</small></div><div class="quantity"><button type="button" aria-label="Намали ${escapeHtml(item.name)}" data-change="-1" data-id="${item.id}">−</button><span>${item.quantity}</span><button type="button" aria-label="Добави още ${escapeHtml(item.name)}" data-change="1" data-id="${item.id}">+</button></div></div>`).join('');
  saveCart();
}

function showMenuFeedback(text) {
  const feedback = document.querySelector('#menu-feedback');
  feedback.textContent = text;
  feedback.classList.remove('feedback-pop');
  void feedback.offsetWidth;
  feedback.classList.add('feedback-pop');
}

document.querySelectorAll('.add-btn').forEach(button => button.addEventListener('click', () => {
  const card = button.closest('.product-card');
  const id = Number(card.dataset.productId);
  const old = cart.get(id);
  cart.set(id, {id, name:card.dataset.name, price:Number(card.dataset.price), quantity:old ? old.quantity + 1 : 1});
  renderCart();
  showMenuFeedback(`${card.dataset.name} е добавен в поръчката.`);
  button.classList.add('added');
  button.querySelector('span').textContent = 'Добавено';
  setTimeout(() => { button.classList.remove('added'); button.querySelector('span').textContent = 'Добави'; }, 900);
}));

document.querySelectorAll('.category-tab').forEach(tab => tab.addEventListener('click', () => {
  document.querySelectorAll('.category-tab').forEach(item => item.classList.remove('active'));
  tab.classList.add('active');
  const category = tab.dataset.category;
  let visible = 0;
  document.querySelectorAll('.product-card').forEach(card => {
    const isVisible = category === 'all' || card.dataset.category === category;
    card.classList.toggle('is-hidden', !isVisible);
    if (isVisible) visible += 1;
  });
  document.querySelector('#no-products').classList.toggle('hidden', visible > 0);
  document.querySelector('#menu-feedback').textContent = `${visible} ${visible === 1 ? 'продукт' : 'продукта'} в тази категория.`;
}));

document.querySelector('#cart-items').addEventListener('click', event => {
  const button = event.target.closest('[data-change]');
  if (!button) return;
  const id = Number(button.dataset.id);
  const item = cart.get(id);
  if (!item) return;
  item.quantity += Number(button.dataset.change);
  if (item.quantity <= 0) cart.delete(id);
  renderCart();
});

document.querySelector('#order-form').addEventListener('submit', async event => {
  event.preventDefault();
  const message = document.querySelector('#order-message');
  const submitButton = event.target.querySelector('button[type="submit"]');
  message.className = 'message';
  message.textContent = '';
  if (!cart.size) {
    message.className = 'message error';
    message.textContent = 'Първо добави поне един продукт.';
    document.querySelector('#menu').scrollIntoView({behavior:'smooth'});
    return;
  }
  const customer_name = document.querySelector('#customer-name').value.trim();
  if (customer_name.length < 2) {
    message.className = 'message error';
    message.textContent = 'Напиши име с поне 2 букви.';
    return;
  }
  submitButton.disabled = true;
  submitButton.innerHTML = 'Изпращане… <span>•</span>';
  try {
    const response = await fetch('/api/orders', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({customer_name, items:[...cart.values()].map(({id,quantity}) => ({product_id:id, quantity}))})});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Възникна грешка.');
    const itemSummary = data.items.map(item => `<li>${item.quantity} × ${escapeHtml(item.product_name)}</li>`).join('');
    const confirmation = document.querySelector('#confirmation');
    confirmation.classList.remove('hidden');
    confirmation.innerHTML = `<div class="confirmation-top"><span class="success-mark">✓</span><div><p class="eyebrow">Стъпка 3 · Готово</p><h2>Поръчката е приета!</h2><p>Браво, ${escapeHtml(data.customer_name)}. Запази тези данни:</p></div></div><div class="confirmation-grid"><div><small>Номер на поръчката</small><strong>${escapeHtml(data.order_number)}</strong></div><div><small>Готова около</small><strong>${escapeHtml(data.pickup_at_display)}</strong></div><div class="pickup-code-box"><small>Личен код за получаване</small><strong id="pickup-code">${escapeHtml(data.pickup_code)}</strong><button id="copy-code" type="button">Копирай кода</button></div></div><div class="confirmation-order"><strong>Какво поръча:</strong><ul>${itemSummary}</ul></div><p class="confirmation-note">Покажи кода на служителя, когато вземеш храната си.</p>`;
    if (orderChannel) orderChannel.postMessage({order_number:data.order_number, customer_name:data.customer_name});
    cart.clear();
    sessionStorage.removeItem(cartStorageKey);
    renderCart();
    event.target.reset();
    confirmation.scrollIntoView({behavior:'smooth', block:'start'});
    document.querySelector('#copy-code').addEventListener('click', async () => {
      try { await navigator.clipboard.writeText(data.pickup_code); document.querySelector('#copy-code').textContent = 'Кодът е копиран ✓'; }
      catch (_error) { document.querySelector('#copy-code').textContent = 'Запиши кода: ' + data.pickup_code; }
    });
  } catch (error) {
    message.className = 'message error';
    message.textContent = error.message;
  } finally {
    submitButton.disabled = false;
    submitButton.innerHTML = 'Потвърди поръчката <span>→</span>';
  }
});

restoreCart();
renderCart();
