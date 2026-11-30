// Password visibility and image previews for the account and trip forms.
(() => {
    document.querySelectorAll('[data-password-toggle]').forEach((button) => {
        const input = document.getElementById(button.getAttribute('aria-controls'));
        if (!input) return;
        button.addEventListener('click', () => {
            const show = input.type === 'password';
            input.type = show ? 'text' : 'password';
            button.textContent = show ? 'Hide' : 'Show';
            button.setAttribute('aria-pressed', String(show));
        });
    });
    document.querySelectorAll('[data-upload]').forEach((upload) => {
        const input = upload.querySelector('input[type="file"]');
        const preview = upload.querySelector('[data-image-preview]');
        const clear = upload.querySelector('input[type="checkbox"]');
        if (!input || !preview) return;
        const initial = preview.cloneNode(true);
        let previewUrl;
        const reset = () => {
            if (previewUrl) URL.revokeObjectURL(previewUrl);
            previewUrl = undefined;
            preview.replaceChildren(...Array.from(initial.childNodes, (node) => node.cloneNode(true)));
        };
        input.addEventListener('change', () => {
            reset();
            const file = input.files[0];
            if (!file) return;
            if (clear) clear.checked = false;
            if (!file.type.startsWith('image/')) return;
            const image = document.createElement('img');
            image.alt = 'Selected image preview';
            previewUrl = URL.createObjectURL(file);
            image.src = previewUrl;
            preview.replaceChildren(image);
        });
        if (clear) clear.addEventListener('change', () => {
            reset();
            if (clear.checked) {
                input.value = '';
                const label = document.createElement('span');
                label.textContent = 'Image will be removed when saved';
                preview.replaceChildren(label);
            }
        });
        window.addEventListener('pagehide', () => { if (previewUrl) URL.revokeObjectURL(previewUrl); });
    });
})();
