/* ── theme.js ── Dark-first theme toggle ── */
(function() {
    // Dark is default. Only add .light if user explicitly chose light.
    const saved = localStorage.getItem('theme');
    if (saved === 'light') {
        document.documentElement.classList.add('light');
    }
    // If saved === 'dark' or null (first visit), we stay in dark mode (default).

    // Setup theme toggle button on DOMContentLoaded
    document.addEventListener('DOMContentLoaded', () => {
        const navActions = document.querySelector('.nav-actions') ||
                           document.querySelector('.landing-nav-links');
        if (!navActions) return;

        // Create toggle button with SVG icons (no emoji)
        const toggleBtn = document.createElement('button');
        toggleBtn.id = 'theme-toggle';
        toggleBtn.type = 'button';
        toggleBtn.className = 'btn btn-ghost btn-sm theme-toggle-btn';
        toggleBtn.title = 'Toggle theme';
        toggleBtn.setAttribute('aria-label', 'Toggle light/dark theme');
        toggleBtn.style.cssText = 'border-radius:50%;width:36px;height:36px;display:inline-flex;align-items:center;justify-content:center;padding:0;flex-shrink:0;border:1px solid var(--border);';

        const sunIcon = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="5"/><line x1="12" y1="1" x2="12" y2="3"/><line x1="12" y1="21" x2="12" y2="23"/><line x1="4.22" y1="4.22" x2="5.64" y2="5.64"/><line x1="18.36" y1="18.36" x2="19.78" y2="19.78"/><line x1="1" y1="12" x2="3" y2="12"/><line x1="21" y1="12" x2="23" y2="12"/><line x1="4.22" y1="19.78" x2="5.64" y2="18.36"/><line x1="18.36" y1="5.64" x2="19.78" y2="4.22"/></svg>';
        const moonIcon = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>';

        const isLight = document.documentElement.classList.contains('light');
        toggleBtn.innerHTML = isLight ? moonIcon : sunIcon;

        navActions.insertBefore(toggleBtn, navActions.firstChild);

        toggleBtn.addEventListener('click', () => {
            const currentlyLight = document.documentElement.classList.contains('light');
            if (currentlyLight) {
                // Switch to dark (default)
                document.documentElement.classList.remove('light');
                localStorage.setItem('theme', 'dark');
                toggleBtn.innerHTML = sunIcon;
            } else {
                // Switch to light
                document.documentElement.classList.add('light');
                localStorage.setItem('theme', 'light');
                toggleBtn.innerHTML = moonIcon;
            }
        });
    });
})();
