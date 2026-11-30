(() => {
    const section = document.querySelector('[data-share-url]');
    if (!section) return;

    const url = section.dataset.shareUrl;
    const input = document.getElementById('profile-share-link');
    const status = section.querySelector('[data-share-status]');

    section.querySelector('[data-copy-profile]').addEventListener('click', async () => {
        try {
            if (!navigator.clipboard) throw new Error('Clipboard unavailable');

            await navigator.clipboard.writeText(url);
            status.textContent = 'Link copied.';
        } catch {
            input.focus();
            input.select();
            status.textContent = 'Link selected. Press Ctrl+C or Cmd+C to copy it.';
        }
    });

    const share = section.querySelector('[data-share-profile]');

    if (navigator.share) {
        share.hidden = false;

        share.addEventListener('click', async () => {
            try {
                await navigator.share({
                    title: 'Adventure Archive',
                    text: 'Connect with me on Adventure Archive',
                    url
                });
            } catch (error) {
                if (error.name !== 'AbortError') {
                    status.textContent = 'Use Copy link, Email link, or Text link instead.';
                }
            }
        });
    }
})();