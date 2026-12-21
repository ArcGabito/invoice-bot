'use strict';

// Pantalla de revisión: bandeja, datos editables, incidencias, historial y documento.
// Sin dependencias externas ni innerHTML con datos: todo el texto se inserta con textContent.

const csrf = document.querySelector('meta[name="csrf-token"]').content;
const state = { view: 'pending', selected: null, meta: null, detail: null };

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
const audit = document.getElementById('audit');
function showQueue() {
  previewPanel.hidden = true;
  queue.hidden = false;
  document.getElementById('preview').replaceChildren();
}
document.getElementById('back').onclick = () => {
  showQueue();
  filterQueue();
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
  const selected = document.querySelector('#queue-list tr.selected:not([hidden])');
  audit.hidden = !selected;
  detail.hidden = !selected && previewPanel.hidden;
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
  if (state.selected && !list.querySelector('tr.selected') && !queue.hidden) {
    state.selected = state.detail = null;
  }
  const first = list.querySelector('tr:not([hidden])');
  if (!state.selected && first && !queue.hidden && matchMedia('(min-width: 961px)').matches) {
    await select(Number(first.dataset.id));
  }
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
  filterQueue();
  detail.scrollTop = 0;
  if (matchMedia('(max-width: 960px)').matches) audit.scrollIntoView({block:'start'});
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

function accountPanel(invoice) {
  const panel = el('details', {class:'account-panel'}, el('summary', {}, 'Cuenta contable'));
  if (invoice.account_code || invoice.accounting_source === 'manual') {
    panel.append(el('p', {}, invoice.account_code || 'Sin cuenta asignada'));
    return panel;
  }
  const concept = el('input', {maxlength:350, placeholder:'Ej. Servicio mensual de internet'});
  const request = el('button', {type:'button'}, 'Sugerir cuenta');
  const output = el('p', {role:'status'});
  const accept = el('button', {type:'button', hidden:''}, 'Asignar cuenta');
  const path = '/api/v1/invoices/' + invoice.id + '/accounting';
  let suggestion;
  concept.oninput = () => { accept.hidden = true; output.textContent = ''; };
  request.onclick = async () => {
    if (!concept.value.trim()) { concept.focus(); return; }
    request.disabled = concept.disabled = true;
    accept.hidden = true;
    output.textContent = 'Consultando…';
    try {
      suggestion = await api(path + '/suggestion', {method:'POST', body:{concept:concept.value}});
      const origin = {ai:'Propuesta de IA', history:'Historial del proveedor'}[suggestion.source];
      output.textContent = suggestion.account_code
        ? [origin || 'Cuenta existente', suggestion.account_code, suggestion.description].filter(Boolean).join(' · ')
        : 'Sin propuesta. Revisa el concepto o el catálogo.';
      accept.hidden = !origin || !suggestion.account_code;
    } catch (error) { output.textContent = error.message; }
    finally { request.disabled = concept.disabled = false; }
  };
  accept.onclick = async () => {
    accept.disabled = request.disabled = concept.disabled = true;
    try {
      const result = await api(path, {method:'PATCH', body:{account_code:suggestion.account_code, only_if_missing:true}});
      invoice.account_code = result.account_code;
      panel.replaceChildren(el('summary', {}, 'Cuenta contable'), el('p', {}, 'Cuenta asignada · ' + result.account_code));
    } catch (error) {
      output.textContent = error.message;
      accept.disabled = request.disabled = concept.disabled = false;
    }
  };
  panel.append(el('label', {}, 'Concepto de la compra', concept),
    el('p', {class:'small'}, 'Si no hay historial, se enviarán el concepto y el catálogo a la IA. Omite datos sensibles. La consulta puede generar un cargo.'),
    request, output, accept);
  return panel;
}

function renderDetail() {
  const { invoice, issues, actions, mail_origins: origins } = state.detail;
  const inputFor = field =>
    el('label', {}, FIELD_LABELS[field] ?? field,
      el('input', { name: field, value: fieldValue(invoice, field), dataset: { original: fieldValue(invoice, field) },
        oninput: (e) => e.target.classList.toggle('changed', e.target.value !== e.target.dataset.original) }));
  const form = el('form', { class: 'fields', onsubmit: (e) => e.preventDefault() });
  const groups = [
    ['Datos del comprobante', ['document_type','currency','series','number','issue_date','due_date']],
    ['Emisor y cliente', ['supplier_name','supplier_ruc','supplier_country','supplier_tax_id','customer_name','customer_ruc']],
    ['Importes e impuestos', ['total','igv','subtotal','taxable_amount','exempt_amount','unaffected_amount',
      'discount_amount','prepaid_amount','isc','icbper','other_charges','other_taxes']],
    ['Detracción', ['detraction_code','detraction_percent','detraction_account','detraction_amount']]
  ];
  const remaining = new Set(state.meta.fields);
  function group(title, names, open = false) {
    const fields = names.filter(name => remaining.delete(name));
    if (fields.length) form.append(el('details', {open: open ? '' : null},
      el('summary', {}, title), el('div', {class:'field-grid'}, fields.map(inputFor))));
  }
  groups.forEach(([title,names], index) => group(title,names,index === 0 && matchMedia('(min-height: 950px)').matches));
  group('Otros datos', [...remaining]);
  if (state.meta.can_review && invoice.review_status !== 'rejected') form.append(accountPanel(invoice));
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
      el('strong', {title:issue.rule_code}, SEVERITY_LABELS[issue.severity]), ' · ', issue.message,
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
  const identifier = [invoice.series, invoice.number].filter(Boolean).join('-') || invoice.file_name;
  const unresolved = issues.filter(i => !i.resolved_at && i.severity !== 'info').length;
  audit.replaceChildren(
    el('h2', {}, 'Validación · ', identifier),
    unresolved ? el('p', {}, 'Incidencias pendientes de resolver: ', unresolved)
      : el('p', {}, 'Sin incidencias pendientes.'),
    issueList,
  );
  if (actions.length) audit.append(el('details', {}, el('summary', {}, 'Historial de cambios (' + actions.length + ')'), history));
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
    form, el('label', {}, 'Nota de revisión', note),
    el('p', {class:'small'}, 'Obligatoria para aprobar con errores o rechazar.'), actionsBar,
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
    detail.hidden = audit.hidden = true;
    detail.replaceChildren();
    audit.replaceChildren();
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
