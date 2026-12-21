'use strict';

const $ = id => document.getElementById(id);
const csrf = document.querySelector('meta[name="csrf-token"]').content;
const titles = { resumen: 'Resumen general', trabajos: 'Trabajos', empresas: 'Empresas', usuarios: 'Usuarios', servicios: 'Servicios' };
const states = { succeeded: 'Completado', queued: 'En cola', running: 'En curso', failed: 'Fallido', retrying: 'Reintento', cancelled: 'Cancelado' };
const tasks = {
  'inbox.collect':'Recoger comprobantes', 'documents.scan':'Buscar documentos',
  'documents.process':'Procesar documento', 'documents.retry':'Reintentar documentos',
  'fx.fetch':'Consultar tipo de cambio', 'sunat.verify':'Verificar en SUNAT',
  'sunat.ruc_status':'Consultar RUC', 'exports.monthly':'Exportar el mes',
  'db.backup':'Crear copia de seguridad', 'jobs.purge':'Limpiar historial',
  'bot.cycle':'Ejecutar ciclo completo', 'purchasing.match':'Comparar con orden de compra',
  'approvals.start':'Solicitar aprobación de pago', 'approvals.remind':'Recordar aprobaciones',
  'webhooks.deliver':'Enviar notificación web', 'webhooks.sweep':'Revisar notificaciones pendientes',
  'sunat.reverify':'Revalidar en SUNAT', 'compliance.alerts':'Consultar alertas tributarias',
  'sire.sync':'Descargar propuesta de compras del SIRE',
  'payments.schedule':'Programar pago'
};
const taskLabel = id => Object.hasOwn(tasks,id) ? tasks[id] : id;
const authLabels = {managed_identity:'Identidad administrada', api_key:'API key', none:'Sin clave'};
const reviews = { approved: 'Aprobados', pending: 'Por revisar', rejected: 'Rechazados' };
const roles = Object.fromEntries([...document.querySelectorAll('#access option')].map(o => [o.value, o.text]));
const number = n => n == null ? '—' : n.toLocaleString('es-PE');
const date = value => value ? new Date(value).toLocaleString('es-PE', {dateStyle:'short', timeStyle:'short'}) : '—';
const hours = value => value == null ? '—' : number(value) + ' h';
let companies = [], page = 0, generation = 0, chartData;
const pageSize = 20;

async function api(path, method = 'GET', body) {
  const headers = { 'X-CSRF-Token': csrf };
  if (body != null && !(body instanceof FormData)) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(body);
  }
  const response = await fetch('/api/v1/' + path, {method, headers, body, cache: 'no-store'});
  if (response.status === 401) location.assign('/login?next=admin');
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Error de servidor ' + response.status);
  return data;
}

function node(tag, text, cls) {
  const element = document.createElement(tag);
  if (text != null) element.textContent = text;
  if (cls) element.className = cls;
  return element;
}
function pair(label, value, cls) {
  const row = node('div', null, 'pair');
  row.append(node('span', label, cls), node('strong', value));
  return row;
}
function button(text, action) {
  const b = node('button', text);
  b.addEventListener('click', () => perform(b, action));
  return b;
}
function badge(label, cls) { return node('span', label, 'badge ' + cls); }
function table(id, headers, rows, empty) {
  const root = $(id);
  if (!rows.length) return root.replaceChildren(node('div', empty, 'empty'));
  const t = node('table');
  const head = t.createTHead().insertRow();
  headers.forEach(label => head.append(node('th', label)));
  const body = t.createTBody();
  for (const cells of rows) {
    const row = body.insertRow();
    cells.forEach((value, i) => {
      const cell = row.insertCell();
      cell.dataset.label = headers[i];
      cell.append(value ?? '—');
    });
  }
  root.replaceChildren(t);
}
function toast(message) {
  $('toast').textContent = message;
  $('toast').hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { $('toast').hidden = true; }, 5500);
}
function showError(error) {
  $('error').textContent = error.message;
  $('error').hidden = false;
}
async function perform(control, action) {
  if (control.disabled) return;
  control.disabled = true;
  $('error').hidden = true;
  try { await action(); } catch (error) { showError(error); }
  finally { control.disabled = false; }
}

function svg(tag, attributes) {
  const shape = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key, value] of Object.entries(attributes)) shape.setAttribute(key, value);
  return shape;
}
function drawChart() {
  const width = $('chart').clientWidth;
  if (!width || !chartData) return;
  const height = $('chart').clientHeight;
  const baseline = height - 28;
  const scale = baseline - 10;
  const chart = svg('svg', {viewBox:'0 0 ' + width + ' ' + height, 'aria-label':'Comprobantes por día de recepción, UTC'});
  const max = Math.ceil(Math.max(1, ...chartData.map(d => d.received)) / 4) * 4;
  const left = 16 + String(max).length * 7;
  const step = (width - left) / chartData.length;
  for (let i = 0; i <= 4; i++) {
    const y = baseline - i * scale / 4;
    chart.append(svg('line', {x1:left, x2:width, y1:y, y2:y, 'stroke-dasharray':i ? '4 4' : ''}));
    const text = svg('text', {x:left-10, y:y+4, 'text-anchor':'end'});
    text.textContent = max * i / 4;
    chart.append(text);
  }
  for (const d of chartData) {
    const x = left + (d.day - 1) * step;
    const label = 'Día ' + d.day + ' · ' + d.received + ' recibidos · ' + d.straight_through + ' sin intervención';
    const group = svg('g', {tabindex:0, role:'img', 'aria-label':label});
    group.append(svg('rect', {x, y:6, width:step, height:scale+6, fill:'transparent'}));
    for (const [value, color] of [[d.received,'blue'], [d.straight_through,'teal']]) {
      if (!value) continue;
      const h = scale * value / max;
      group.append(svg('rect', {x:x + step * .17, y:baseline-h, height:h, width:step * .66, class:'bar ' + color, rx:2}));
    }
    if ((d.day-1) % (step < 15 ? 5 : 3) === 0) {
      const text = svg('text', {x:x + step/2, y:height-8, 'text-anchor':'middle'});
      text.textContent = d.day;
      group.append(text);
    }
    for (const event of ['pointerenter','focus','click']) {
      group.addEventListener(event, () => { $('chart-detail').textContent = label; });
    }
    chart.append(group);
  }
  $('chart').replaceChildren(chart);
}
new ResizeObserver(drawChart).observe($('chart'));

function overview(data) {
  for (const id of ['received','paid','authorized']) $(id).textContent = number(data[id]);
  $('pending').textContent = number(data.review.pending || 0);
  $('chart').hidden = $('chart-detail').hidden = !data.received;
  $('no-activity').hidden = Boolean(data.received);
  chartData = data.daily;
  drawChart();
  $('chart-detail').textContent = data.received ? 'Día de recepción (UTC) · Selecciona un día para ver sus cifras.' : 'Sin comprobantes en este periodo.';
  $('total').textContent = number(data.received);
  const circle = {cx:60, cy:60, r:51, pathLength:100, transform:'rotate(-90 60 60)'};
  $('ring').replaceChildren(svg('circle', circle));
  $('breakdown').replaceChildren();
  let offset = 0;
  for (const [key, label] of Object.entries(reviews)) {
    const count = data.review[key] || 0;
    const segment = count / (data.received || 1) * 100;
    if (count) $('ring').append(svg('circle', {...circle, class:key, 'stroke-dasharray':segment + ' 100', 'stroke-dashoffset':-offset}));
    offset += segment;
    $('breakdown').append(pair(label, number(count), key));
  }
  $('performance').replaceChildren(
    pair('Con advertencias', number(data.validation.warning || 0)),
    pair('Con errores', number(data.validation.error || 0)),
    pair('Sin intervención', data.straight_through_rate == null ? '—' : number(Math.round(data.straight_through_rate * 1000) / 10) + ' %'),
    pair('Mediana hasta autorizar', hours(data.median_hours_to_authorize)),
    pair('De autorización a pago', hours(data.median_hours_authorize_to_pay)),
    pair('Observados por SUNAT', number(data.sunat_observed)),
    pair('Costo de IA estimado', data.ai_cost_usd == null ? 'Sin tarifa' : 'USD ' + data.ai_cost_usd.toFixed(4))
  );
}

function jobTable(items, recent = false) {
  const headers = ['Tarea','Fecha y hora','Estado'];
  const hasActions = !recent && items.some(j => ['cancelled','failed','queued','retrying'].includes(j.status));
  if (!recent) headers.push('Cola','Intentos');
  if (hasActions) headers.push('Acción');
  const rows = items.map(job => {
    const task = node('span',taskLabel(job.task));
    task.title = job.task;
    const row = [task, date(job.created_at), badge(states[job.status], job.status)];
    if (recent) return row;
    const retry = ['cancelled','failed'].includes(job.status);
    const cancel = ['queued','retrying'].includes(job.status);
    const label = retry ? 'Reintentar' : 'Cancelar';
    const action = retry || cancel ? button(label, async () => {
      if (!confirm('¿' + label.toLowerCase() + ' el trabajo #' + job.id + ' (' + job.task + ')?')) return;
      await api('jobs/' + job.id + (retry ? '/retry' : '/cancel'), 'POST');
      await refresh();
    }) : '—';
    task.prepend('#' + job.id + ' · ');
    return [...row, job.queue, job.attempts + '/' + job.max_attempts, ...(hasActions ? [action] : [])];
  });
  table(recent ? 'recent' : 'jobs', headers, rows, 'No hay trabajos para mostrar.');
}

function displayServices(data) {
  $('edit-ai').onclick = () => aiForm(data);
  $('active-ai').replaceChildren(
    pair('Proveedor', data.provider === 'mock' ? 'Simulado' : aiLabels[data.provider]),
    pair(data.provider === 'azure' ? 'Despliegue' : 'Modelo',data.model),
    pair('Autenticación',authLabels[data.ai.auth]),
    pair('Configuración', data.ai.revision ? 'Panel · versión ' + data.ai.revision : 'Entorno')
  );
  $('services').replaceChildren(
    pair('SQL Server','Conectado'),
    pair('Cola · ' + data.queue, data.queue_ok ? 'Disponible' : 'Sin conexión'),
    pair('Verificación SUNAT', data.sunat ? 'Activada' : 'Desactivada'),
    pair('Correo', data.mail === 'none' ? 'Desactivado' : data.mail),
    pair('Inicio de sesión OIDC', data.sso ? 'Activado' : 'Desactivado')
  );
  $('check-ai').disabled = data.provider === 'mock';
  const verify = $('verify-ai');
  const result = $('verify-result');
  verify.disabled = data.provider === 'mock';
  result.className = '';
  result.textContent = data.provider === 'mock' ? 'Configura un proveedor real para ejecutar las pruebas.' : '';
  const current = generation;
  verify.onclick = async () => {
    if (!confirm('Se enviará una factura ficticia al modelo activo. La consulta puede generar un cargo. ¿Continuar?')) return;
    verify.disabled = true;
    result.className = '';
    result.textContent = 'Validando la extracción de una factura ficticia…';
    try {
      const report = await api('admin/check-ai/extraction?revision=' + data.ai.revision, 'POST');
      if (generation !== current) return;
      result.className = 'success';
      result.textContent = [
        'Extracción correcta', report.model, authLabels[report.auth], report.fields.length + ' campos verificados',
        number(Math.round(report.elapsed_ms / 10) / 100) + ' s'
      ].join(' · ');
    } catch (error) {
      if (generation === current) { result.className = 'error'; result.textContent = error.message; }
    } finally {
      if (generation === current) verify.disabled = false;
    }
  };
  $('counts').replaceChildren(...Object.entries(states).map(([state,label]) =>
    pair(label, number(data.jobs.filter(j => j.status === state).reduce((n,j) => n + j.n, 0)), 'dot ' + state)));
}
function directory(type, items, text, render) {
  const input = $('find-' + type);
  input.oninput = () => {
    const term = normalize(input.value.trim());
    const matches = items.filter(item => normalize(text(item)).includes(term));
    $(type + '-count').textContent = number(matches.length) + ' de ' + number(items.length);
    render(matches, 'Sin coincidencias. Prueba con otro término.');
  };
  input.oninput();
}
function displayUsers(items, empty) {
  const names = new Map(companies.map(c => [c.id, c.name]));
  const rows = items.map(user => {
    const name = node('strong', user.display_name);
    name.append(node('small', user.username));
    const scope = user.all_companies ? 'Todas' : user.company_ids.map(id => names.get(id)).join(', ') || 'Ninguna';
    const actions = node('div');
    if (user.id === Number(document.body.dataset.user)) actions.textContent = 'Tu cuenta';
    else {
      actions.append(button('Editar', () => userForm(user)));
      if (user.active && user.auth_provider === 'local') {
        actions.append(button('Restablecer contraseña', async () => {
          if (!confirm('¿Generar otra contraseña y cerrar todas las sesiones de ' + user.username + '?')) return;
          const result = await api('admin/users/' + user.id + '/reset-password', 'POST');
          $('secret').textContent = result.password;
          $('password').showModal();
        }));
      }
    }
    return [name, roles[user.role], scope, date(user.last_login_at),
      user.active ? badge('Activo', 'succeeded') : badge('Inactivo', 'cancelled'),
      actions];
  });
  table('users', ['Nombre','Rol','Empresas','Último ingreso','Estado','Acceso'], rows, empty);
}
async function refresh() {
  const id = ++generation;
  const hash = location.hash.slice(1);
  const view = Object.hasOwn(titles, hash) ? hash : 'resumen';
  $('title').textContent = titles[view];
  $('error').hidden = true;
  $('updated').textContent = 'Actualizando…';
  $('reload').disabled = true;
  for (const a of document.querySelectorAll('nav a')) {
    if (a.hash === '#' + view) {
      a.setAttribute('aria-current', 'page');
    } else a.removeAttribute('aria-current');
  }
  for (const section of document.querySelectorAll('main section')) section.hidden = true;
  $('company').hidden = $('month').hidden = view !== 'resumen';
  try {
    if (['resumen','empresas','usuarios'].includes(view)) {
      const result = await api('companies');
      if (id !== generation) return;
      companies = result.items;
      const selected = $('company').value;
      $('company').replaceChildren(new Option('Todas las empresas',''), ...companies.map(c => new Option(c.name,c.id)));
      if (companies.some(c => String(c.id) === selected)) $('company').value = selected;
    }
    if (view === 'resumen') {
      if (!$('month').value || !$('month').validity.valid) throw new Error('Selecciona un mes válido.');
      const params = new URLSearchParams({month:$('month').value});
      if ($('company').value) params.set('company_id',$('company').value);
      const [data,jobs] = await Promise.all([api('admin/overview?' + params), api('jobs?limit=5')]);
      if (id !== generation) return;
      overview(data);
      jobTable(jobs.items, true);
    } else if (view === 'empresas') {
      directory('company', companies, c => c.name + ' ' + c.ruc, (items, empty) =>
        table('companies', ['Razón social','RUC','Agente de retención','Buen contribuyente','Estado'],
          items.map(c => [c.name, c.ruc, c.retention_agent ? 'Sí' : 'No', c.good_taxpayer ? 'Sí' : 'No',
          c.active ? badge('Activa','succeeded') : badge('Inactiva','cancelled')]), companies.length ? empty : 'Registra tu primera empresa para asignar sus comprobantes.'));
    } else if (view === 'usuarios') {
      const data = await api('admin/users');
      if (id !== generation) return;
      directory('user', data.items, u => [u.display_name,u.username,roles[u.role]].join(' '), displayUsers);
    } else if (view === 'trabajos') {
      const params = new URLSearchParams({limit:pageSize + 1,offset:page * pageSize});
      if ($('job-filter').value) params.set('status',$('job-filter').value);
      const [jobs,schedules] = await Promise.all([api('jobs?' + params), api('schedules')]);
      if (id !== generation) return;
      jobTable(jobs.items.slice(0,pageSize));
      $('page').textContent = 'Página ' + (page + 1);
      $('prev').disabled = !page;
      $('next').disabled = jobs.items.length <= pageSize;
      const clock = new Intl.DateTimeFormat('es-PE', {
        dateStyle:'short', timeStyle:'short', timeZone:$('schedules').dataset.timezone
      });
      table('schedules', ['Tarea','Cron','Próxima ejecución','Estado','Horario'], schedules.items.map(s =>
        [taskLabel(s.task),s.cron,s.enabled && s.next_run_at ? clock.format(new Date(s.next_run_at)) : '—',
          s.enabled ? badge('Activa','succeeded') : badge('Pausada','cancelled'),
          button('Editar', () => scheduleForm(s))]), 'Sin programaciones registradas.');
    } else {
      const data = await api('admin/services');
      if (id !== generation) return;
      displayServices(data);
    }
    $(view).hidden = false;
    $('updated').textContent = 'Actualizado a las ' + new Date().toLocaleTimeString('es-PE');
  } catch (error) {
    if (id === generation) { showError(error); $('updated').textContent = 'No se pudo actualizar'; }
  } finally {
    if (id === generation) $('reload').disabled = false;
  }
}

function openDialog(id) {
  const dialog = $(id);
  dialog.querySelector('.form-error').textContent = '';
  dialog.showModal();
}
function bindForm(id, action) {
  const dialog = $(id);
  dialog.querySelector('form').addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const submit = form.querySelector('.primary');
    if (submit.disabled) return;
    submit.disabled = true;
    dialog.querySelector('.form-error').textContent = 'Guardando…';
    try {
      const result = await action(new FormData(form), form);
      dialog.close();
      if (result?.password) {
        $('secret').textContent = result.password;
        $('password').showModal();
      } else toast(result?.message || 'Cambios guardados');
      await refresh();
    } catch (error) {
      dialog.querySelector('.form-error').textContent = error.message;
    } finally { submit.disabled = false; }
  });
}
function scheduleForm(schedule) {
  const form = $('schedule').querySelector('form');
  const {preset, cron, enabled} = form.elements;
  form.dataset.schedule = schedule.name;
  $('schedule-title').textContent = 'Horario · ' + schedule.name;
  cron.value = schedule.cron;
  enabled.checked = schedule.enabled;
  preset.value = [...preset.options].some(o => o.value === cron.value) ? cron.value : '';
  preset.onchange = () => {
    if (preset.value) cron.value = preset.value;
    else cron.focus();
  };
  cron.oninput = () => { preset.value = ''; };
  openDialog('schedule');
}
bindForm('schedule', (data, form) => api('admin/schedules/' + encodeURIComponent(form.dataset.schedule), 'PUT', {
  cron:data.get('cron'), enabled:data.has('enabled')
}));
function updateScope() {
  const controls = $('access').querySelector('form').elements;
  controls.all.disabled = controls.role.value === 'admin';
  if (controls.all.disabled) controls.all.checked = true;
  $('access').querySelector('fieldset').hidden = controls.all.checked;
}
function userForm(user) {
  const form = $('access').querySelector('form');
  const controls = form.elements;
  form.reset();
  form.dataset.id = user?.id || '';
  $('access-title').textContent = user ? 'Editar acceso' : 'Nuevo usuario';
  for (const key of ['username','display_name']) {
    controls[key].disabled = Boolean(user);
    controls[key].value = user?.[key] || '';
  }
  controls.active.checked = user?.active ?? true;
  controls.active.parentElement.hidden = !user;
  controls.role.value = user?.role || 'accountant';
  controls.all.checked = user?.all_companies ?? false;
  $('scope').replaceChildren(...companies.map(c => {
    const label = node('label');
    const input = node('input');
    input.type = 'checkbox';
    input.name = 'company_ids';
    input.value = c.id;
    input.checked = user?.company_ids.includes(c.id) || false;
    label.append(input,c.name);
    return label;
  }));
  if (!companies.length) $('scope').textContent = 'Primero registra una empresa o permite el acceso a todas.';
  updateScope();
  openDialog('access');
}
$('access').addEventListener('change', updateScope);
$('password').addEventListener('close', () => { $('secret').textContent = ''; });
$('new-user').onclick = () => userForm();
bindForm('access', (data, form) => {
  const id = form.dataset.id;
  const body = {role:data.get('role'), company_ids:form.elements.all.checked ? null : data.getAll('company_ids').map(Number)};
  if (id) {
    body.active = data.has('active');
    return api('admin/users/' + id + '/access','PUT',body);
  }
  return api('admin/users','POST',{...body, username:data.get('username'),display_name:data.get('display_name')});
});
bindForm('new-company', data => api('companies','POST',{
  name:data.get('name'), ruc:data.get('ruc'), retention_agent:data.has('retention_agent'), good_taxpayer:data.has('good_taxpayer')
}));
bindForm('upload', async data => {
  const result = await api('documents','POST',data);
  if (result.job?.status === 'failed') throw new Error('Falló el procesamiento. Consulta Trabajos.');
  return {message: 'Lote recibido · Trabajo #' + result.job.id + ' · ' + states[result.job.status]};
});
for (const control of document.querySelectorAll('[data-open]')) {
  control.onclick = () => {
    const dialog = $(control.dataset.open);
    dialog.querySelector('form').reset();
    openDialog(dialog.id);
  };
}
for (const control of document.querySelectorAll('[data-close]')) {
  control.onclick = () => control.closest('dialog').close();
}
const aiLabels = {ollama:'Ollama', azure:'Azure AI Foundry', compatible:'Chat Completions'};
const aiDialog = $('ai-config');
const aiControls = aiDialog.querySelector('form').elements;
function aiBody() {
  const {provider,endpoint,model,auth,api_key} = aiControls;
  return {provider:provider.value,endpoint:endpoint.value.trim(),model:model.value.trim(),
    auth:auth.value,api_key:auth.value === 'api_key' ? api_key.value.trim() || null : null,
    revision:Number(aiDialog.dataset.revision)};
}
function aiForm(data) {
  const current = data.ai;
  const {provider, endpoint, model, auth, api_key} = aiControls;
  aiDialog.dataset.revision = current.revision;
  provider.value = current.provider === 'mock' ? 'ollama' : current.provider;
  function updateKey() {
    const withKey = auth.value === 'api_key';
    const insecure = location.protocol !== 'https:' &&
      !['localhost','127.0.0.1','[::1]'].includes(location.hostname);
    auth.setCustomValidity(withKey && insecure ? 'Abre el panel por HTTPS para gestionar claves.' : '');
    api_key.disabled = insecure;
    const keep = current.has_key && provider.value === current.provider &&
      endpoint.value.trim().replace(/\/+$/, '') === current.endpoint;
    $('ai-key-field').hidden = !withKey;
    api_key.required = withKey && !keep;
    api_key.placeholder = insecure ? 'Abre el panel por HTTPS' :
      keep ? 'En blanco conserva la clave guardada' : 'Introduce la clave del servicio';
    if (!withKey) api_key.value = '';
    $('ai-hint').textContent = provider.value === 'ollama' ?
      'Usa la URL base del servicio privado. La prueba consulta los modelos instalados.' :
      'Usa un modelo con salida JSON Schema. La prueba envía una consulta breve que puede generar un cargo.';
  }
  function setProvider() {
    const azure = provider.value === 'azure';
    const same = provider.value === current.provider;
    const ollama = provider.value === 'ollama';
    endpoint.placeholder = azure ? 'https://recurso.services.ai.azure.com/openai/v1' :
      ollama ? 'http://ollama:11434' : 'https://servidor/v1';
    endpoint.value = same ? current.endpoint : ollama ? data.ollama_base : '';
    $('model-label').textContent = azure ? 'Nombre del despliegue' : 'Modelo';
    model.value = same ? current.model : ollama ? data.ollama_model : '';
    auth.querySelector('[value=none]').disabled = azure;
    auth.querySelector('[value=managed_identity]').disabled = !azure;
    auth.value = same ? current.auth : ollama ? 'none' : 'api_key';
    api_key.value = '';
    updateKey();
  }
  endpoint.oninput = () => { api_key.value = ''; updateKey(); };
  auth.onchange = updateKey;
  provider.onchange = setProvider;
  aiDialog.oninput = () => {
    $('probe-result').textContent = '';
    aiDialog.querySelector('.form-error').textContent = '';
  };
  aiDialog.oninput();
  setProvider();
  openDialog('ai-config');
}
aiDialog.addEventListener('close', () => { aiControls.api_key.value = ''; });
$('probe-ai').onclick = async () => {
  if (!aiDialog.querySelector('form').reportValidity()) return;
  const body = aiBody();
  const message = aiDialog.querySelector('.form-error');
  $('probe-ai').disabled = true;
  message.textContent = '';
  $('probe-result').textContent = 'Comprobando…';
  try {
    await api('admin/check-ai', 'POST', body);
    if (JSON.stringify(body) === JSON.stringify(aiBody())) $('probe-result').textContent = 'Conexión correcta. Cambios aún sin guardar.';
  } catch (error) {
    $('probe-result').textContent = '';
    message.textContent = error.message;
  } finally { $('probe-ai').disabled = false; }
};
bindForm('ai-config', async () => {
  await api('admin/ai','PUT',aiBody());
  return {message:'Configuración guardada para los próximos trabajos'};
});
$('check-ai').onclick = () => perform($('check-ai'), async () => {
  await api('admin/check-ai','POST');
  toast('Conexión correcta. El modelo está disponible.');
});
$('logout').onclick = () => perform($('logout'), async () => {
  await api('auth/logout','POST');
  location.replace('/login');
});
for (const [key,label] of Object.entries(states)) $('job-filter').add(new Option(label,key));
$('prev').onclick = () => { page--; refresh(); };
$('next').onclick = () => { page++; refresh(); };
$('job-filter').onchange = () => { page = 0; refresh(); };
$('company').onchange = $('month').onchange = $('reload').onclick = refresh;
const find = $('find');
const results = $('results');
const normalize = text => text.toLowerCase().normalize('NFD').replace(/\p{M}/gu, '');
function findSection() {
  results.replaceChildren();
  for (const link of document.querySelectorAll('.rail nav a')) {
    if (normalize(link.textContent).includes(normalize(find.value.trim()))) {
      const result = link.cloneNode(true);
      result.removeAttribute('aria-current');
      results.append(result);
    }
  }
  if (!results.childElementCount) results.append(node('p', 'Sin coincidencias'));
  results.hidden = false;
}
function closeSearch() {
  results.hidden = true;
  find.value = '';
}
find.onfocus = find.oninput = find.onclick = findSection;
find.parentElement.onfocusout = event => {
  if (!find.parentElement.contains(event.relatedTarget)) closeSearch();
};
results.onclick = closeSearch;
document.addEventListener('keydown', event => {
  if (document.querySelector('dialog[open]')) return;
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault();
    find.focus();
    findSection();
  }
  if (results.hidden) return;
  if (event.key === 'Escape') { find.focus(); closeSearch(); }
  if (event.key === 'Enter' && event.target === find) results.querySelector('a')?.click();
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault();
    const links = [find, ...results.querySelectorAll('a')];
    const next = links.indexOf(event.target) + (event.key === 'ArrowDown' ? 1 : -1);
    links[(next + links.length) % links.length].focus();
  }
});
window.addEventListener('hashchange', refresh);
refresh();
