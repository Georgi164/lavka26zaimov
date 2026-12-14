const verifyForm = document.querySelector('#verify-form');
const loginMessage = document.querySelector('#login-message');

verifyForm.addEventListener('submit', async event => {
  event.preventDefault(); const code = document.querySelector('#login-code').value.trim();
  const response = await fetch('/api/staff/login/verify', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({code}) });
  const data = await response.json(); loginMessage.className = response.ok ? 'message' : 'message error'; loginMessage.textContent = data.message || data.error;
  if (response.ok) window.location.href = '/staff';
});
