const monitor = (() => {
    const box = document.querySelector('#render-status');
    const label = box.querySelector('span');
    const view = document.querySelector('#view-preview');
    const dismiss = document.querySelector('#dismiss-status');
    const dialog = document.querySelector('#browser-preview');
    const image = dialog.querySelector('img');
    const title = document.title;
    const phases = {preview: 'Rendering preview…', render: 'Rendering for display…', display: 'Updating display…'};
    let preview = sessionStorage.getItem('framePreview');
    let autoOpen = false;
    let previousPhase = null;
    let timer, sequence = 0;

    function show() {
        image.src = `/api/refresh/${preview}/preview`;
        dialog.showModal();
    }

    function paint(phase, message = '', ready = false) {
        const text = phases[phase] || message;
        const status = text || 'Idle';
        if (label.textContent !== status) label.textContent = status;
        box.toggleAttribute('data-busy', !!phase);
        dismiss.hidden = !!phase || !preview;
        view.hidden = !ready;
        document.title = text ? `${text} · ${title}` : title;
        document.querySelectorAll('[data-render]').forEach(button => button.disabled = !!phase);
    }

    async function check() {
        clearTimeout(timer);
        const current = ++sequence;
        try {
            const query = preview ? `?preview=${encodeURIComponent(preview)}` : '';
            const response = await fetch('/api/refresh' + query, {cache: 'no-store'});
            if (!response.ok) throw new Error();
            const state = await response.json();
            if (sequence !== current) return;
            const ready = state.preview === 'complete';
            let message = '';
            if (ready) message = 'Preview ready';
            else if (preview && !state.preview) message = 'Preview unavailable.';
            else if (state.preview === 'failed') message = 'Preview failed. Check your settings.';
            else if (state.preview === 'expired') message = 'Preview expired.';
            if (!state.phase && previousPhase) {
                if (previousPhase !== 'preview') {
                    message = state.failed ? 'Display refresh failed.' : 'Display refresh complete.';
                }
                document.dispatchEvent(new Event('display-finished'));
            }
            previousPhase = state.phase;
            paint(state.phase, message, ready);
            if (ready && autoOpen) {
                autoOpen = false;
                show();
            }
        } catch {
            if (sequence === current) paint(null, 'Can’t reach the frame.');
        } finally {
            if (sequence === current) timer = setTimeout(check, box.hasAttribute('data-busy') ? 1500 : 10000);
        }
    }

    view.onclick = show;
    dialog.onclick = event => {
        if (event.target === dialog) dialog.close();
    };
    image.onerror = () => {
        dialog.close();
        paint(null, 'Preview unavailable. Try again.');
    };
    dismiss.onclick = () => {
        sessionStorage.removeItem('framePreview');
        preview = null;
        autoOpen = false;
        image.removeAttribute('src');
        paint(null);
    };
    document.addEventListener('visibilitychange', check);
    window.addEventListener('pageshow', check);
    return {
        check,
        preview(url) {
            preview = url.split('/').pop();
            sessionStorage.setItem('framePreview', preview);
            autoOpen = true;
            paint('preview');
            check();
        }
    };
})();

function trackPreview(url) {
    monitor.preview(url);
}

async function waitForRefresh(response) {
    const accepted = await response.json();
    if (!response.ok) throw new Error(accepted.error || accepted.message);
    if (response.status !== 202) return accepted;
    monitor.check();

    while (true) {
        await new Promise(resolve => setTimeout(resolve, 2000));
        const status = await fetch(accepted.status_url, {cache: 'no-store'});
        const result = await status.json();
        if (!status.ok) throw new Error(result.error);
        if (result.status !== 'running') monitor.check();
        if (result.status === 'complete') return {success: true, message: 'Refresh complete.'};
        if (result.status !== 'running') {
            throw new Error('Refresh failed. Check the device log in Settings.');
        }
    }
}
