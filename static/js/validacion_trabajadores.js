(() => {
 const enhance = (root) => {
  root.querySelectorAll('input[data-digits]').forEach((input) => {
    if (input.dataset.digitsReady) return;
    input.dataset.digitsReady = 'true';
    const length = Number(input.dataset.digits);
    input.addEventListener('input', () => {
      input.value = input.value.replace(/[^0-9]/g, '').slice(0, length);
      input.setCustomValidity('');
    });
    input.addEventListener('invalid', () => {
      const label = input.name === 'dni' ? 'El DNI' : 'El teléfono';
      input.setCustomValidity(`${label} debe tener exactamente ${length} dígitos.`);
    });
  });
 };
 if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => enhance(document));
 else enhance(document);
 document.addEventListener('iic:modal-ready', (event) => enhance(event.detail.root));
})();
