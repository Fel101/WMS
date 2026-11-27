(function () {
    'use strict';
    const modal = document.getElementById('assignModal');
    const form = document.getElementById('assignForm');
    function closeModal() { modal.style.display = 'none'; }
    document.querySelectorAll('[data-open-assign-modal]').forEach((button) => {
        button.addEventListener('click', () => {
            const code = button.dataset.routeCode;
            document.getElementById('modalRouteCode').value = code;
            form.action = `/route/${encodeURIComponent(code)}/assign`;
            modal.style.display = 'flex';
        });
    });
    document.querySelectorAll('[data-close-assign-modal]').forEach((button) => {
        button.addEventListener('click', closeModal);
    });
    modal.addEventListener('click', (event) => { if (event.target === modal) closeModal(); });
    document.addEventListener('keydown', (event) => { if (event.key === 'Escape') closeModal(); });
}());
