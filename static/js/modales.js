/* Shared progressive dialogs. Django remains the authority for permissions and validation. */
(() => {
  'use strict';
  const dialog = document.getElementById('iic-modal');
  const discard = document.getElementById('iic-discard');
  if (!dialog || typeof dialog.showModal !== 'function') return;
  const body = dialog.querySelector('.iic-modal__body');
  const footer = dialog.querySelector('.iic-modal__footer');
  const title = dialog.querySelector('#iic-modal-title');
  const subtitle = dialog.querySelector('.iic-modal__subtitle');
  const parser = new DOMParser();
  const actionSelector = '.form-actions, .modal-actions, .evidence-form-actions, .evidence-delete-actions, .settings-savebar, .confirm-actions';
  let opener = null, sourceURL = '', returnURL = location.href;
  let baseline = '', busy = false, uncertain = false, controller = null, generation = 0;
  let closing = false, afterDiscard = null;
  const plain = (value) => (value || '').replace(/\s+/g, ' ').trim();
  const form = () => body.querySelector('form[method="post" i]');
  const snapshot = () => {
    const current = form();
    return current ? JSON.stringify([...new FormData(current)].filter(([key]) => key !== 'csrfmiddlewaretoken')
      .map(([key, value]) => [key, value instanceof File ? `${value.name}:${value.size}:${value.lastModified}` : value])) : '';
  };
  const dirty = () => Boolean(form()) && snapshot() !== baseline;
  const parse = (html) => parser.parseFromString(html, 'text/html');
  const contentIn = (doc) => doc.querySelector('.modal-overlay.is-open [data-modal-content]') || doc.querySelector('[data-modal-content]');

  function status(message, isError = false) {
    let node = body.querySelector('[data-modal-status]');
    if (!node) {
      node = document.createElement('p'); node.dataset.modalStatus = ''; node.tabIndex = -1;
      body.prepend(node);
    }
    node.className = `iic-modal__status${isError ? ' iic-modal__error' : ''}`;
    node.setAttribute('role', isError ? 'alert' : 'status'); node.textContent = message;
    if (isError) { node.focus(); body.scrollTop = 0; }
    return node;
  }
  function cancelButton(label = 'Cancelar') {
    const button = document.createElement('button'); button.type = 'button';
    button.dataset.modalClose = ''; button.textContent = label; return button;
  }
  function finishClose() {
    controller?.abort(); generation++;
    dialog.close(); dialog.classList.remove('is-closing'); closing = false;
    body.replaceChildren(); footer.replaceChildren(); baseline = ''; uncertain = false;
    if (opener?.isConnected) opener.focus({ preventScroll: true });
  }
  function close() {
    if (!dialog.open || busy || closing) return;
    closing = true;
    document.dispatchEvent(new CustomEvent('iic:modal-before-close', { detail: { root: body } }));
    dialog.classList.add('is-closing');
    setTimeout(finishClose, matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 180);
  }
  function protect(action) {
    if (busy || closing) return;
    if (!dirty()) { action(); return; }
    afterDiscard = action;
    if (!discard.open) discard.showModal();
    discard.querySelector('[data-discard-keep]').focus();
  }
  discard.querySelector('[data-discard-keep]').addEventListener('click', () => discard.close());
  discard.querySelector('[data-discard-confirm]').addEventListener('click', () => {
    const action = afterDiscard; discard.close(); afterDiscard = null; action?.();
  });
  dialog.addEventListener('cancel', (event) => { event.preventDefault(); protect(close); });
  dialog.addEventListener('click', (event) => {
    if (event.target.closest('[data-modal-close]')) { event.preventDefault(); protect(close); return; }
    const rect = dialog.getBoundingClientRect();
    if (event.target === dialog && (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom)) protect(close);
  });

  // Native modal dialogs make all background elements inert and contain keyboard focus.
  // A single scroll lock covers settings, photographs and nested discard confirmations.
  const dialogs = [...document.querySelectorAll('dialog')];
  let scrollLock = null;
  function syncScrollLock() {
    if (dialogs.some((item) => item.open)) {
      if (scrollLock) return;
      const root = document.documentElement;
      scrollLock = { overflow: document.body.style.overflow, rootOverflow: root.style.overflow, padding: document.body.style.paddingRight, x: scrollX, y: scrollY };
      const gap = innerWidth - root.clientWidth;
      if (gap > 0) document.body.style.paddingRight = `${gap + parseFloat(getComputedStyle(document.body).paddingRight || 0)}px`;
      document.body.style.overflow = 'hidden'; root.style.overflow = 'hidden';
    } else if (scrollLock) {
      document.body.style.overflow = scrollLock.overflow;
      document.body.style.paddingRight = scrollLock.padding;
      document.documentElement.style.overflow = scrollLock.rootOverflow;
      window.scrollTo(scrollLock.x, scrollLock.y); scrollLock = null;
    }
  }
  dialogs.forEach((item) => new MutationObserver(syncScrollLock).observe(item, { attributes: true, attributeFilter: ['open'] }));

  function prepareFields(root) {
    root.querySelectorAll('input, select, textarea').forEach((field) => {
      if (field.required && field.labels?.length) {
        const label = field.labels[0];
        if (!label.textContent.includes('*')) {
          const star = document.createElement('span'); star.className = 'iic-modal__required'; star.textContent = ' *'; star.setAttribute('aria-hidden', 'true'); label.append(star);
        }
      }
      const group = field.closest('.form-field, .field, .modal-field, .evidence-field, .settings-field');
      const error = group?.querySelector('.errorlist, .field-error, .evidence-field-error:not([hidden]), .settings-field-error');
      if (error && plain(error.textContent)) {
        error.id ||= `${field.id}-error`;
        field.setAttribute('aria-invalid', 'true');
        field.setAttribute('aria-describedby', [...new Set([...(field.getAttribute('aria-describedby') || '').split(' '), error.id])].filter(Boolean).join(' '));
      }
      if (field.tagName === 'TEXTAREA') field.rows = Math.min(field.rows || 3, 3);
    });
  }
  function uniqueIds(root) {
    const ids = new Map();
    root.querySelectorAll('[id]').forEach((node, index) => {
      const previous = node.id; node.id = `iic-field-${generation}-${index}`; ids.set(previous, node.id);
    });
    root.querySelectorAll('*').forEach((node) => {
      ['for', 'aria-labelledby', 'aria-describedby', 'aria-controls', 'list', 'form'].forEach((attribute) => {
        if (node.hasAttribute(attribute)) node.setAttribute(attribute, node.getAttribute(attribute).split(/\s+/).map((id) => ids.get(id) || id).join(' '));
      });
      const href = node.getAttribute('href');
      if (href?.startsWith('#') && ids.has(href.slice(1))) node.setAttribute('href', `#${ids.get(href.slice(1))}`);
    });
  }
  function mount(content, url, invalid = false, oldFiles = []) {
    document.dispatchEvent(new CustomEvent('iic:modal-before-close', { detail: { root: body } }));
    const region = document.importNode(content, true);
    region.removeAttribute('id'); region.removeAttribute('role'); region.removeAttribute('aria-modal');
    region.removeAttribute('aria-labelledby'); region.removeAttribute('tabindex');
    region.querySelectorAll('script, style, [data-close-modal], .modal-close').forEach((node) => node.remove());
    const heading = region.querySelector('h1, h2');
    title.textContent = region.dataset.modalTitle || plain(heading?.textContent) || 'Formulario';
    subtitle.textContent = /eliminar|finalizar/i.test(title.textContent) ? 'Revisa los datos antes de confirmar.' : 'Completa la información del registro.';
    const headingBlock = heading?.closest('header, .section-header, .modal-header, .settings-heading');
    if (headingBlock && !headingBlock.querySelector('input, select, textarea')) headingBlock.remove();
    else heading?.remove();
    region.querySelectorAll('.settings-back, .eyebrow, .evidence-eyebrow, .modal-icon').forEach((node) => node.remove());
    uniqueIds(region);
    body.replaceChildren(region); footer.replaceChildren();
    dialog.dataset.size = region.dataset.modalSize || 'standard';
    const current = form();
    if (current) {
      current.action = new URL(current.getAttribute('action') || url, url).href;
      current.id ||= `iic-form-${generation}`;
      // Keep selected files when Django sends a bound form back after validation.
      oldFiles.forEach((input) => {
        const replacement = [...current.querySelectorAll('input[type="file"]')].find((candidate) => candidate.name === input.name);
        if (!replacement) return;
        [...input.attributes].forEach((attribute) => { if (attribute.name !== 'type') input.removeAttribute(attribute.name); });
        [...replacement.attributes].forEach((attribute) => input.setAttribute(attribute.name, attribute.value));
        replacement.replaceWith(input);
      });
      const actions = region.querySelector(actionSelector);
      if (actions) {
        actions.querySelectorAll('button, input[type="submit"]').forEach((button) => {
          if (button.type === 'submit') button.setAttribute('form', current.id);
        });
        footer.append(...actions.childNodes); actions.remove();
      }
      // Actions are outside the scrollable form, but retain native form association.
      footer.querySelectorAll('a').forEach((link) => {
        if (/cancelar|volver|cerrar/i.test(link.textContent)) link.replaceWith(cancelButton(plain(link.textContent)));
      });
      region.querySelectorAll('a').forEach((link) => {
        if (/^(cancelar|volver|cerrar)(\s|$)/i.test(plain(link.textContent))) link.replaceWith(cancelButton(plain(link.textContent)));
      });
      if (!footer.querySelector('[data-modal-close]')) footer.prepend(cancelButton());
      if (!invalid) baseline = snapshot();
    } else {
      footer.append(cancelButton('Cerrar'));
      baseline = '';
      subtitle.textContent = 'Información del registro';
    }
    prepareFields(region);
    document.dispatchEvent(new CustomEvent('iic:modal-ready', { detail: { root: region } }));
    if (invalid) status('Revisa los campos indicados. Tus datos se conservan.', true);
    const focusTarget = region.querySelector('[aria-invalid="true"]') || region.querySelector('input:not([type="hidden"]):not([disabled]), select:not([disabled]), textarea:not([disabled])');
    (focusTarget || dialog.querySelector('[data-modal-close]'))?.focus({ preventScroll: true });
    body.scrollTop = 0;
  }

  async function open(url, trigger) {
    const destination = new URL(url, location.href);
    if (destination.origin !== location.origin) return;
    controller?.abort(); controller = new AbortController();
    const requestNumber = ++generation;
    if (!dialog.open) { opener = trigger || document.activeElement; returnURL = location.href; }
    sourceURL = destination.href; busy = false; uncertain = false; baseline = '';
    body.replaceChildren(); footer.replaceChildren(cancelButton());
    title.textContent = 'Cargando formulario'; subtitle.textContent = 'Un momento, por favor.';
    dialog.dataset.size = 'standard'; status('Cargando…');
    if (!dialog.open) dialog.showModal();
    try {
      const response = await fetch(sourceURL, { credentials: 'same-origin', signal: controller.signal, headers: { 'X-IIC-Modal': '1' } });
      const doc = parse(await response.text());
      if (requestNumber !== generation) return;
      if (!response.ok) throw new Error(response.status === 403 ? 'No tienes permiso para realizar esta operación.' : 'No se pudo cargar el formulario. Inténtalo de nuevo.');
      const region = contentIn(doc);
      if (!region) {
        status('Este contenido requiere abrir la página completa.', true);
        const link = document.createElement('a'); link.href = response.url; link.textContent = 'Abrir página'; footer.append(link); return;
      }
      mount(region, response.url);
    } catch (error) {
      if (error.name !== 'AbortError' && requestNumber === generation) {
        status(error.message || 'No se pudo cargar el formulario.', true);
        const retry = document.createElement('button'); retry.type = 'button'; retry.textContent = 'Reintentar';
        retry.addEventListener('click', () => open(sourceURL, opener)); footer.append(retry);
      }
    }
  }
  document.addEventListener('click', (event) => {
    const trigger = event.target.closest('[data-modal-url]');
    if (!trigger || event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || trigger.hasAttribute('download') || trigger.target === '_blank') return;
    const url = trigger.dataset.modalUrl || trigger.getAttribute('href');
    if (!url || new URL(url, location.href).origin !== location.origin) return;
    event.preventDefault();
    protect(() => {
      // Opening a form from a photo viewer must not leave two background layers.
      document.querySelectorAll('dialog[open]:not(#iic-modal):not(#iic-discard)').forEach((item) => item.close());
      open(url, trigger);
    });
  });
  dialog.addEventListener('invalid', (event) => {
    event.target.setAttribute('aria-invalid', 'true');
    event.target.closest('form')?.classList.add('app-was-validated');
  }, true);
  dialog.addEventListener('input', (event) => {
    if (event.target.validity?.valid) event.target.removeAttribute('aria-invalid');
  });
  dialog.addEventListener('submit', async (event) => {
    const current = event.target;
    if (current !== form()) return;
    event.preventDefault();
    if (busy || uncertain || !current.reportValidity()) return;
    const payload = new FormData(current);
    if (event.submitter?.name) payload.append(event.submitter.name, event.submitter.value);
    const selectedFiles = [...current.querySelectorAll('input[type="file"]')].filter((input) => input.files.length);
    const controls = [...dialog.querySelectorAll('button, input, select, textarea')].filter((node) => !node.disabled);
    busy = true; dialog.setAttribute('aria-busy', 'true');
    controls.forEach((node) => { node.disabled = true; });
    status('Guardando…');
    try {
      const response = await fetch(current.action, { method: 'POST', body: payload, credentials: 'same-origin', headers: { 'X-IIC-Modal': '1' } });
      const doc = parse(await response.text());
      controls.forEach((node) => { node.disabled = false; });
      if (response.redirected && response.ok && doc.querySelector('.app-workspace') && !doc.querySelector('input[name="password"]')) {
        // Refresh the exact originating view, preserving its filters and selected tab.
        const serverNotice = doc.querySelector('.messages, .settings-message, .alert-success');
        try { sessionStorage.setItem('iic.modal.saved', plain(serverNotice?.textContent) || 'Operación guardada correctamente.'); } catch (_) { /* Storage is optional. */ }
        baseline = snapshot(); busy = false; finishClose();
        location.assign(returnURL); return;
      }
      const region = contentIn(doc);
      if (!response.redirected && region && (response.ok || response.status === 400 || response.status === 422)) {
        mount(region, current.action, true, selectedFiles);
      } else if (response.status === 403 || response.status === 404 || response.redirected) {
        status(response.status === 403 ? 'No se pudo guardar: tu sesión o tus permisos han cambiado. Tus datos siguen aquí.' : 'No se pudo guardar. Comprueba tu sesión y vuelve a intentarlo.', true);
      } else {
        throw new Error('No se pudo confirmar el guardado.');
      }
    } catch (_) {
      controls.forEach((node) => { node.disabled = false; });
      uncertain = true;
      status('Se perdió la confirmación del guardado. Tus datos se conservan. Comprueba los registros antes de volver a enviarlos para evitar duplicados.', true);
      footer.querySelectorAll('[type="submit"]').forEach((node) => { node.disabled = true; });
      const verify = document.createElement('a'); verify.href = returnURL; verify.target = '_blank'; verify.rel = 'noopener'; verify.textContent = 'Comprobar registros'; footer.append(verify);
    } finally {
      busy = false; dialog.removeAttribute('aria-busy');
      controls.forEach((node) => { if (!(uncertain && node.type === 'submit')) node.disabled = false; });
    }
  });
  window.addEventListener('beforeunload', (event) => {
    if (dialog.open && (busy || dirty())) { event.preventDefault(); event.returnValue = ''; }
  });
  // URLs bookmarked from the former server-rendered worker/assignment dialogs still work.
  const initial = document.querySelector('.modal-overlay.is-open [data-modal-content]');
  if (initial) {
    const overlay = initial.closest('.modal-overlay');
    const cancel = initial.querySelector('a[data-close-modal], a[href]');
    returnURL = cancel?.href || location.href; sourceURL = location.href;
    const region = initial.cloneNode(true); overlay.remove();
    document.querySelectorAll('.modal-open').forEach((node) => node.classList.remove('modal-open'));
    generation++; mount(region, sourceURL); dialog.showModal();
    history.replaceState(null, '', returnURL);
  }
  try {
    const notice = sessionStorage.getItem('iic.modal.saved');
    if (notice) {
      sessionStorage.removeItem('iic.modal.saved');
      const node = document.createElement('p'); node.className = 'iic-modal__status'; node.role = 'status'; node.textContent = notice;
      document.getElementById('app-content')?.prepend(node);
    }
  } catch (_) { /* Storage is optional. */ }
  prepareFields(document);
})();
