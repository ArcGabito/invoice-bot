'use strict';

// Pantalla de revisión: bandeja, datos editables, incidencias, historial y documento.
// Sin dependencias externas ni innerHTML con datos: todo el texto se inserta con textContent.

const csrf = document.querySelector('meta[name="csrf-token"]').content;
const state = { view: 'pending', initial: true, selected: null, meta: null, detail: null };

const STATUS_LABELS = {
  valid: 'válida', warning: 'advertencias', error: 'errores',
  pending: 'pendiente', approved: 'aprobada', rejected: 'rechazada',
};
const SEVERITY_LABELS = { error: 'Error', warning: 'Advertencia', info: 'Info' };
const AMOUNT_FIELDS = new Set([
  'subtotal', 'taxable_amount', 'exempt_amount', 'unaffected_amount', 'discount_amount', 'igv',
  'isc', 'icbper', 'other_charges', 'other_taxes', 'total', 'prepaid_amount', 'detraction_amount',
]);
const FIELD_LABELS = {
  supplier_name: 'Emisor', supplier_ruc: 'RUC emisor', supplier_tax_id: 'ID fiscal (exterior)',
  supplier_country: 'País emisor', customer_name: 'Cliente', customer_ruc: 'RUC/DNI cliente',
  document_type: 'Tipo', series: 'Serie', number: 'Número', issue_date: 'Emisión',
  due_date: 'Vencimiento', currency: 'Moneda', detraction_code: 'Cód. detracción',
  detraction_percent: '% detracción', detraction_account: 'Cta. detracciones', subtotal: 'Subtotal',
  taxable_amount: 'Op. gravadas', exempt_amount: 'Op. exoneradas', unaffected_amount: 'Op. inafectas',
  discount_amount: 'Descuentos', igv: 'IGV', isc: 'ISC', icbper: 'ICBPER', other_charges: 'Otros cargos',
  other_taxes: 'Otros tributos', total: 'Total', prepaid_amount: 'Anticipos', detraction_amount: 'Detracción (S/)',
};

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key === 'class') node.className = value;
    else if (key === 'dataset') Object.assign(node.dataset, value);
    else if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
    else if (value !== undefined && value !== null) node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function toast(message) {
  const box = document.getElementById('toast');
  box.textContent = message;
  box.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { box.hidden = true; }, 5000);
}

async function api(path, { method = 'GET', body } = {}) {
  const res = await fetch(path, {
    method,
    credentials: 'same-origin',
    headers: { 'content-type': 'application/json', 'x-csrf-token': csrf },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 401) {
    window.location.assign('/login');
    throw new Error('Sesión vencida');
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(typeof data.detail === 'string' ? data.detail : `Error ${res.status}`);
  return data;
}

const cents = (value) => (value === null || value === undefined ? '' : (Number(value) / 100).toFixed(2));
const badge = (status) => el('span', { class: `badge ${status}` }, STATUS_LABELS[status] ?? status);
const fmtDate = (iso) => (iso ? new Date(iso).toLocaleString('es-PE') : '');

const queue = document.querySelector('.queue');
const previewPanel = document.querySelector('.preview');
const search = document.getElementById('search');
const detail = document.getElementById('detail');
function showQueue() {
  previewPanel.hidden = true;
  queue.hidden = false;
  document.getElementById('preview').replaceChildren();
}
document.getElementById('back').onclick = () => {
  showQueue();
  document.querySelector('#queue-list .selected button')?.focus();
};
function filterQueue() {
  const term = search.value.trim().toLocaleLowerCase('es');
  const rows = document.getElementById('queue-list').rows;
  let visible = 0;
  for (const row of rows) {
    row.hidden = !row.textContent.toLocaleLowerCase('es').includes(term);
    if (!row.hidden) visible++;
  }
  document.getElementById('queue-notes').textContent = visible ? '' :
    rows.length ? 'Sin coincidencias en esta bandeja.' : 'No hay comprobantes en esta bandeja.';
}
search.oninput = () => { showQueue(); filterQueue(); };

let queueRequest = 0;
async function loadQueue() {
  const request = ++queueRequest;
  const data = await api(`/api/v1/queue?view=${state.view}`);
  if (request !== queueRequest) return;
  for (const [key, value] of Object.entries(data.counts)) {
    const counter = document.querySelector(`[data-count="${key}"]`);
    if (counter) counter.textContent = value;
  }
  const list = document.getElementById('queue-list');
  const focused = list.contains(document.activeElement) && document.activeElement.closest('tr')?.dataset.id;
  list.replaceChildren(...data.items.map(item => {
    const selected = item.invoice_id === state.selected;
    const supplier = item.supplier_name || item.file_name;
    const code = [item.series, item.number].filter(Boolean).join('-') || '—';
    return el('tr', {class: selected ? 'selected' : '', dataset: {id:item.invoice_id},
      onclick: () => select(item.invoice_id).catch(error => toast(error.message))},
      el('td', {}, el('button', {title:supplier, 'aria-pressed':selected, 'aria-label':supplier + ' · ' + code}, supplier)),
      el('td', {}, code), el('td', {class:'muted'}, item.issue_date ?? '—'),
      el('td', {class:'amount'}, item.currency ?? '', ' ', cents(item.total_cents) || '—'),
      el('td', {}, badge(item.validation_status)));
  }));
  filterQueue();
  if (focused) list.querySelector(`tr[data-id="${focused}"] button`)?.focus({preventScroll:true});
  const documents = [...(data.failed ?? []), ...(data.needs_ocr ?? [])];
  const box = document.getElementById('documents-box');
  box.hidden = documents.length === 0;
  document.getElementById('documents-list').replaceChildren(
    ...documents.map((d) => el('li', { class: 'small' }, `${d.file_name}: ${d.status === 'needs_ocr' ? 'requiere OCR' : d.error_message ?? d.error_kind}`)),
  );
  if (state.initial && data.items.length && matchMedia('(min-width: 961px)').matches) {
    state.initial = false;
    await select(data.items[0].invoice_id);
  }
  state.initial = false;
}

let selection = 0;
async function select(invoiceId) {
  const request = ++selection;
  const data = await api(`/api/v1/invoices/${invoiceId}`);
  if (request !== selection) return;
  state.selected = invoiceId;
  state.detail = data;
  for (const row of document.getElementById('queue-list').rows) {
    const active = Number(row.dataset.id) === invoiceId;
    row.classList.toggle('selected', active);
    row.querySelector('button').setAttribute('aria-pressed', active);
  }
  renderDetail();
  detail.scrollTop = 0;
  if (matchMedia('(max-width: 960px)').matches) detail.scrollIntoView();
}

function renderPreview() {
  queue.hidden = true;
  previewPanel.hidden = false;
  document.getElementById('back').focus();
  const { invoice } = state.detail;
  const src = `/api/v1/invoices/${invoice.id}/document`;
  const preview = document.getElementById('preview');
  if (invoice.mime_type.startsWith('image/')) preview.replaceChildren(el('img', { src, alt: invoice.file_name }));
  else preview.replaceChildren(el('iframe', { src, title: invoice.file_name }));
}

function fieldValue(invoice, field) {
  if (AMOUNT_FIELDS.has(field)) return cents(invoice[`${field}_cents`]);
  const value = invoice[field];
  return value === null || value === undefined ? '' : String(value);
}

function renderDetail() {
  const { invoice, issues, actions, mail_origins: origins } = state.detail;
  const fields = state.meta.fields.map((field) =>
    el('label', {}, FIELD_LABELS[field] ?? field,
      el('input', { name: field, value: fieldValue(invoice, field), dataset: { original: fieldValue(invoice, field) },
        oninput: (e) => e.target.classList.toggle('changed', e.target.value !== e.target.dataset.original) })),
  );
  const form = el('form', { class: 'fields', onsubmit: (e) => e.preventDefault() }, fields);
  const note = el('textarea', { rows: '2', maxlength: '1000' });
  const rejected = invoice.review_status === 'rejected';
  const run = (fn) => async () => {
    try {
      const result = await fn();
      toast(result?.validation_status ? `Hecho: ${STATUS_LABELS[result.validation_status]}` : 'Hecho');
      if (state.selected === invoice.id) await select(invoice.id);
      await loadQueue();
    } catch (error) {
      toast(error.message);
    }
  };
  const actionsBar = el('div', { class: 'actions' },
    el('button', { class: 'primary', disabled: rejected ? '' : null, onclick: run(() => {
      const changes = {};
      form.querySelectorAll('input.changed').forEach((input) => { changes[input.name] = input.value; });
      if (!Object.keys(changes).length) throw new Error('No cambiaste ningún dato');
      return api(`/api/v1/invoices/${invoice.id}/correct`, { method: 'POST', body: { changes, note: note.value || null } });
    }) }, 'Guardar correcciones'),
    el('button', { disabled: rejected ? '' : null, onclick: run(() => api(`/api/v1/invoices/${invoice.id}/approve`, {
      method: 'POST', body: { note: note.value || null, force: issues.some((i) => i.severity === 'error' && !i.resolved_at) },
    })) }, 'Aprobar'),
    el('button', { class: 'danger', disabled: rejected ? '' : null, onclick: run(() => api(`/api/v1/invoices/${invoice.id}/reject`, {
      method: 'POST', body: { reason: note.value },
    })) }, 'Rechazar'),
    invoice.review_status !== 'pending'
      ? el('button', { onclick: run(() => api(`/api/v1/invoices/${invoice.id}/reopen`, { method: 'POST', body: { note: note.value || null } })) }, 'Reabrir')
      : null,
  );
  const issueList = el('ul', { class: 'issues' }, issues.map((issue) =>
    el('li', { class: `${issue.severity} ${issue.resolved_at ? 'resolved' : ''}` },
      el('strong', {}, `${SEVERITY_LABELS[issue.severity]} · ${issue.rule_code}`), ' ', issue.message,
      issue.expected_value || issue.actual_value
        ? el('div', { class: 'small muted' }, `esperado: ${issue.expected_value ?? '—'} · encontrado: ${issue.actual_value ?? '—'}`)
        : null,
      issue.resolved_at
        ? el('div', { class: 'small muted' }, `Resuelta por ${issue.resolved_by} ${fmtDate(issue.resolved_at)} ${issue.resolution_note ?? ''}`)
        : issue.severity !== 'info'
          ? el('button', { class: 'small', onclick: run(() => api(`/api/v1/issues/${issue.id}/resolve`, { method: 'POST', body: { note: note.value || null } })) }, 'Dar por resuelta')
          : null,
    )));
  const history = el('table', { class: 'history' },
    el('tr', {}, el('th', {}, 'Cuándo'), el('th', {}, 'Quién'), el('th', {}, 'Acción'), el('th', {}, 'Detalle')),
    actions.map((a) => el('tr', {},
      el('td', {}, fmtDate(a.created_at)), el('td', {}, a.user), el('td', {}, a.action),
      el('td', {}, [a.field, a.old_value !== null || a.new_value !== null ? `${a.old_value ?? ''} → ${a.new_value ?? ''}` : '', a.note].filter(Boolean).join(' · ')))));
  const fileType = (invoice.file_name || '').split('.').pop().slice(0, 4).toUpperCase();
  detail.replaceChildren(
    el('div', {class:'metadata'}, el('span', {}, invoice.issue_date ?? 'Sin fecha'), badge(invoice.review_status)),
    el('h2', {}, invoice.supplier_name || invoice.file_name),
    el('div', {class:'total'}, invoice.currency ?? '', ' ', cents(invoice.total_cents) || '—'),
    el('div', {class:'metadata'}, el('strong', {}, [invoice.series, invoice.number].filter(Boolean).join('-')), badge(invoice.validation_status)),
    el('button', {class:'attachment', onclick: renderPreview, title:'Ver documento'},
      el('span', {class:'file-type'}, fileType), el('span', {}, invoice.file_name), el('span', {'aria-hidden':true}, '↗')),
    el('div', { class: 'muted small' },
      `Origen ${invoice.data_source} · SUNAT ${invoice.sunat_status ?? 'sin consultar'}`,
      invoice.exchange_rate ? ` · T.C. ${invoice.exchange_rate} (${invoice.exchange_rate_date})` : ''),
    origins.length
      ? el('div', { class: 'small muted' }, `Llegó por correo: ${origins.map((o) => `${o.sender ?? '?'} · «${o.subject ?? ''}»`).join('; ')}`)
      : '',
    form, el('label', {}, 'Nota para aprobar con errores o rechazar', note), actionsBar,
    el('h3', {}, 'Incidencias'), issueList,
    el('h3', {}, 'Historial'), history,
  );
}

async function main() {
  state.meta = await api('/api/v1/meta');
  const month = new Date().toISOString().slice(0, 7);
  document.getElementById('export-link').href = `/api/v1/exports?format=xlsx&month=${month}`;
  document.getElementById('tabs').addEventListener('click', (event) => {
    const button = event.target.closest('button[data-view]');
    if (!button) return;
    if (state.view === button.dataset.view) return;
    selection++;
    state.selected = state.detail = null;
    detail.replaceChildren(el('p', {class:'muted'}, 'Elige una factura de la lista.'));
    document.getElementById('queue-list').replaceChildren();
    state.view = button.dataset.view;
    search.value = '';
    document.querySelectorAll('#tabs button').forEach(b => {
      b.classList.toggle('active', b === button);
      b.setAttribute('aria-pressed', b === button);
    });
    loadQueue().catch((e) => toast(e.message));
  });
  document.getElementById('logout').addEventListener('click', async () => {
    await api('/api/v1/auth/logout', { method: 'POST' }).catch(() => {});
    window.location.assign('/login');
  });
  document.getElementById('run-button').addEventListener('click', async () => {
    try {
      await api('/api/v1/runs', { method: 'POST' });
      toast('Ciclo lanzado: la bandeja se actualizará al terminar');
      setTimeout(() => loadQueue().catch(() => {}), 15000);
    } catch (error) {
      toast(error.message);
    }
  });
  await loadQueue();
  setInterval(() => loadQueue().catch(() => {}), 60000);
}

main().catch((error) => toast(error.message));
