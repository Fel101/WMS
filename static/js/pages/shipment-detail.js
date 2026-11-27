(function () {
    'use strict';

    const statusSelect = document.getElementById('shipment_status_select');
    if (statusSelect) {
        statusSelect.addEventListener('change', () => {
            if (statusSelect.value && typeof window.updateStatus === 'function') {
                window.updateStatus(Number(statusSelect.dataset.shipmentId), statusSelect.value);
            }
        });
    }

    document.querySelectorAll('form[data-confirm]').forEach((form) => {
        form.addEventListener('submit', (event) => {
            if (!window.confirm(form.dataset.confirm)) event.preventDefault();
        });
    });

    const anchorId = window.location.hash.slice(1);
    const anchor = anchorId ? document.getElementById(anchorId) : null;
    if (anchor) {
        window.setTimeout(() => {
            anchor.scrollIntoView({ behavior: 'smooth', block: 'center' });
            anchor.style.transition = 'box-shadow 0.3s';
            anchor.style.boxShadow = '0 0 0 2px var(--accent-blue)';
            window.setTimeout(() => { anchor.style.boxShadow = ''; }, 1500);
        }, 100);
    }
}());
