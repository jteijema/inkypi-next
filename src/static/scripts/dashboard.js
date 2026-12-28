(() => {
    const panel = document.querySelector('#display');
    const feedback = document.querySelector('#feedback');
    const zoom = document.querySelector('#zoom');
    let updating = false;
    let previous;

    async function sync() {
        const response = await fetch(panel.dataset.url, {cache: 'no-store'});
        if (!response.ok) throw new Error();
        const html = await response.text();
        if (previous !== html) {
            const focus = panel.contains(document.activeElement) && document.activeElement.id;
            panel.innerHTML = html;
            previous = html;
            if (focus) document.getElementById(focus)?.focus({preventScroll: true});
        }
        panel.removeAttribute('data-offline');
    }

    async function check() {
        if (document.hidden || updating || zoom.open) return;
        updating = true;
        try {
            await sync();
        } catch {
            panel.dataset.offline = 'true';
        } finally {
            updating = false;
        }
    }
    setInterval(check, 30000);
    document.addEventListener('visibilitychange', check);
    document.addEventListener('display-finished', check);

    zoom.addEventListener('click', () => zoom.close());
    panel.addEventListener('click', async event => {
        if (event.target.closest('#enlarge')) {
            zoom.querySelector('img').src = panel.querySelector('img').src;
            zoom.showModal();
            return;
        }
        const button = event.target.closest('#refresh');
        if (!button || updating) return;
        updating = true;
        button.disabled = true;
        feedback.textContent = 'Refreshing the frame… You can leave this page.';
        const {url, playlist, plugin, instance} = button.dataset;
        try {
            const response = await fetch(url, {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({playlist_name: playlist, plugin_id: plugin, plugin_instance: instance})
            });
            await waitForRefresh(response);
            feedback.textContent = 'Refresh complete.';
        } catch (error) {
            feedback.textContent = error.message || 'Couldn’t confirm the refresh. Check the connection.';
        } finally {
            updating = false;
            button.disabled = false;
            await check();
        }
    });

    const plugins = document.querySelectorAll('.plugins-container .plugin-item');
    document.querySelector('#filter').addEventListener('input', event => {
        const query = event.target.value.trim().toLowerCase();
        for (const plugin of plugins) {
            plugin.hidden = !plugin.textContent.toLowerCase().includes(query);
        }
        document.querySelector('#empty').hidden = [...plugins].some(plugin => !plugin.hidden);
    });
})();
