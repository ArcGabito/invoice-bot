'use strict';

document.getElementById('login-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const error = document.getElementById('login-error');
  error.textContent = '';
  const body = { username: form.username.value, password: form.password.value };
  const setup = !!form.elements.token;
  if (setup) {
    if (body.password !== form.elements.confirm.value) {
      error.textContent = 'Las contraseñas no coinciden';
      return;
    }
    body.token = form.elements.token.value;
  }
  const submit = form.querySelector('button');
  submit.disabled = true;
  try {
    const res = await fetch(setup ? '/api/v1/auth/setup' : '/api/v1/auth/login', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify(body),
      credentials: 'same-origin',
    });
    if (res.ok) {
      if (setup) {
        form.reset();
        location.replace('/login?next=admin');
        return;
      }
      window.location.assign(new URLSearchParams(location.search).get('next') === 'admin' ? '/admin' : '/');
      return;
    }
    const data = await res.json().catch(() => ({}));
    error.textContent = typeof data.detail === 'string' ? data.detail : 'No se pudo iniciar sesión';
  } catch {
    error.textContent = 'No se pudo contactar con el servidor';
  } finally {
    submit.disabled = false;
  }
});
