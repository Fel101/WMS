(function () {
    'use strict';

    const scanInput = document.getElementById('receipt-scan-input');
    const items = Array.from(document.querySelectorAll('.material-item'));
    if (scanInput) {
        scanInput.addEventListener('input', () => {
            const query = scanInput.value.trim().toLowerCase();
            items.forEach((item) => {
                const match = !query || `${item.dataset.sku || ''} ${item.dataset.name || ''}`.toLowerCase().includes(query);
                item.hidden = !match;
                item.style.outline = query && match ? '2px solid var(--accent-blue)' : '';
            });
        });
        scanInput.addEventListener('keydown', (event) => {
            if (event.key !== 'Enter') return;
            event.preventDefault();
            const match = items.find((item) => !item.hidden);
            match?.scrollIntoView({ behavior: 'smooth', block: 'center' });
            match?.querySelector('input[type="number"]')?.focus();
        });
    }

    document.addEventListener('click', (event) => {
        const stepButton = event.target.closest('[data-qty-step]');
        if (stepButton) {
            const input = stepButton.parentElement.querySelector('input[type="number"]');
            const next = (Number.parseInt(input.value || '0', 10) || 0) + Number(stepButton.dataset.qtyStep);
            input.value = Math.max(Number(input.min || 0), Math.min(Number(input.max || 999999), next));
        }
    });
    document.getElementById('markAllReceivedButton')?.addEventListener('click', () => {
        items.forEach((item) => {
            const input = item.querySelector('input[type="number"]');
            input.value = input.dataset.expected || input.value;
        });
    });
    document.getElementById('clearReceiptQuantitiesButton')?.addEventListener('click', () => {
        items.forEach((item) => { item.querySelector('input[type="number"]').value = 0; });
    });
}());
