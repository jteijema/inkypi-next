(() => {
    const key = 'inkypi-theme';
    const system = matchMedia('(prefers-color-scheme: dark)');
    function apply() {
        const theme = localStorage.getItem(key) || (system.matches ? 'dark' : 'light');
        document.documentElement.dataset.theme = theme;
        const button = document.querySelector('.dark-mode-toggle');
        if (button) button.setAttribute('aria-pressed', String(theme === 'dark'));
    }
    apply();
    system.addEventListener('change', apply);
    document.addEventListener('DOMContentLoaded', () => {
        apply();
        document.querySelector('.dark-mode-toggle')?.addEventListener('click', () => {
            localStorage.setItem(key, document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark');
            apply();
        });
    });
})();
