/* Progressive enhancement: every gallery image remains a normal detail link. */
(() => {
    'use strict';

    const dialog = document.getElementById('evidence-lightbox');
    const imageLinks = Array.from(document.querySelectorAll('[data-evidence-open]'));
    if (dialog && typeof dialog.showModal === 'function' && imageLinks.length) {
        const photo = dialog.querySelector('[data-lightbox-image]');
        const loadError = dialog.querySelector('[data-lightbox-error]');
        const previous = dialog.querySelector('[data-lightbox-previous]');
        const next = dialog.querySelector('[data-lightbox-next]');
        let activeIndex = 0;
        let openingLink = null;

        const displayImage = (index) => {
            activeIndex = Math.max(0, Math.min(imageLinks.length - 1, index));
            const link = imageLinks[activeIndex];
            const data = link.dataset;
            loadError.hidden = true;
            photo.hidden = false;
            photo.alt = data.evidenceTitle;
            photo.src = data.evidenceSrc;
            dialog.querySelector('#evidence-lightbox-title').textContent = data.evidenceTitle;
            dialog.querySelector('#evidence-lightbox-description').textContent = data.evidenceDescription || 'Sin descripción adicional.';
            dialog.querySelector('[data-lightbox-category]').textContent = data.evidenceCategory;
            dialog.querySelector('[data-lightbox-date]').textContent = `${data.evidenceDate} · Lima`;
            dialog.querySelector('[data-lightbox-position]').textContent = `${activeIndex + 1} / ${imageLinks.length}`;
            dialog.querySelector('[data-lightbox-detail]').href = link.href;
            previous.disabled = activeIndex === 0;
            next.disabled = activeIndex === imageLinks.length - 1;
            previous.hidden = imageLinks.length < 2;
            next.hidden = imageLinks.length < 2;
        };

        imageLinks.forEach((link, index) => {
            link.addEventListener('click', (event) => {
                if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey || event.button !== 0) return;
                event.preventDefault();
                openingLink = link;
                displayImage(index);
                dialog.showModal();
            });
        });
        previous.addEventListener('click', () => displayImage(activeIndex - 1));
        next.addEventListener('click', () => displayImage(activeIndex + 1));
        dialog.querySelector('[data-lightbox-close]').addEventListener('click', () => dialog.close());
        dialog.addEventListener('click', (event) => {
            if (event.target !== dialog) return;
            const bounds = dialog.getBoundingClientRect();
            if (event.clientX < bounds.left || event.clientX > bounds.right || event.clientY < bounds.top || event.clientY > bounds.bottom) dialog.close();
        });
        dialog.addEventListener('keydown', (event) => {
            if (event.key === 'ArrowLeft') { event.preventDefault(); displayImage(activeIndex - 1); }
            if (event.key === 'ArrowRight') { event.preventDefault(); displayImage(activeIndex + 1); }
        });
        dialog.addEventListener('close', () => {
            photo.removeAttribute('src');
            if (openingLink) openingLink.focus();
        });
        photo.addEventListener('error', () => {
            if (!dialog.open || !photo.getAttribute('src')) return;
            photo.hidden = true;
            loadError.hidden = false;
        });
    }

    const enhanceUpload = (root) => {
    const uploadForm = root.querySelector('[data-evidence-upload]');
    if (uploadForm) {
        if (uploadForm.dataset.uploadReady) return;
        uploadForm.dataset.uploadReady = 'true';
        const listeners = new AbortController();
        const input = uploadForm.querySelector('input[type="file"][name="imagen"]');
        const preview = uploadForm.querySelector('[data-upload-preview]');
        const placeholder = uploadForm.querySelector('[data-upload-placeholder]');
        const photo = uploadForm.querySelector('[data-upload-image]');
        const error = uploadForm.querySelector('[data-upload-error]');
        let objectUrl = null;

        const releasePreview = () => {
            if (objectUrl) URL.revokeObjectURL(objectUrl);
            objectUrl = null;
            photo.removeAttribute('src');
            preview.hidden = true;
            placeholder.hidden = false;
        };

        if (input) {
            const helpIds = new Set((input.getAttribute('aria-describedby') || '').split(' ').filter(Boolean));
            const help = uploadForm.querySelector('.evidence-field-help[id]');
            if (help) helpIds.add(help.id);
            input.setAttribute('aria-describedby', Array.from(helpIds).join(' '));
            const updatePreview = () => {
                releasePreview();
                error.hidden = true;
                error.textContent = '';
                input.setCustomValidity('');
                const file = input.files && input.files[0];
                if (!file) return;
                if (file.size > 8 * 1024 * 1024) {
                    error.textContent = 'La imagen supera los 8 MB. Selecciona un archivo de menor tamaño.';
                    error.hidden = false;
                    input.setCustomValidity(error.textContent);
                    return;
                }
                // MIME data can be absent in some browsers; the server validates the file.
                if (file.type && !['image/jpeg', 'image/png', 'image/webp'].includes(file.type)) {
                    error.textContent = 'Selecciona una imagen JPG, PNG o WebP.';
                    error.hidden = false;
                    input.setCustomValidity(error.textContent);
                    return;
                }
                objectUrl = URL.createObjectURL(file);
                photo.src = objectUrl;
                uploadForm.querySelector('[data-upload-filename]').textContent = `${file.name} · ${(file.size / (1024 * 1024)).toFixed(2)} MB${input.files.length > 1 ? ` · ${input.files.length} fotografías` : ''}`;
                preview.hidden = false;
                placeholder.hidden = true;
            };
            input.addEventListener('change', updatePreview, { signal: listeners.signal });
            photo.addEventListener('error', () => {
                if (!objectUrl) return;
                releasePreview();
                error.textContent = 'No se puede mostrar la vista previa. Verifica que sea una imagen JPG, PNG o WebP válida.';
                error.hidden = false;
            }, { signal: listeners.signal });
            window.addEventListener('pagehide', releasePreview, { signal: listeners.signal });
            document.addEventListener('iic:modal-before-close', (event) => {
                if (event.detail.root.contains(uploadForm)) { releasePreview(); listeners.abort(); }
            }, { signal: listeners.signal });
            if (input.files.length) updatePreview();
        }
    }
    };
    enhanceUpload(document);
    document.addEventListener('iic:modal-ready', (event) => enhanceUpload(event.detail.root));
})();
