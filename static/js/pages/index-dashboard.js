(function () {
    'use strict';

    const rows = Array.from(document.querySelectorAll('.inventory-row'));
    const searchInput = document.getElementById('searchInventory');
    let selectedCategory = 'all';

    function refreshInventory() {
        const query = searchInput ? searchInput.value.trim().toLowerCase() : '';
        rows.forEach((row) => {
            const categoryMatches = selectedCategory === 'all'
                || row.dataset.category === selectedCategory;
            const searchMatches = !query || row.textContent.toLowerCase().includes(query);
            row.hidden = !(categoryMatches && searchMatches);
        });
    }

    document.querySelectorAll('[data-inventory-category]').forEach((button) => {
        button.addEventListener('click', () => {
            selectedCategory = button.dataset.inventoryCategory;
            document.querySelectorAll('[data-inventory-category]').forEach((candidate) => {
                candidate.classList.toggle('active', candidate === button);
            });
            refreshInventory();
        });
    });

    if (searchInput) searchInput.addEventListener('input', refreshInventory);

    document.querySelectorAll('[data-section-toggle]').forEach((button) => {
        const sectionName = button.dataset.sectionToggle;
        const body = document.getElementById(`${sectionName}-body`);
        const chevron = button.querySelector('.section-chevron');
        if (!body) return;
        body.hidden = true;
        button.setAttribute('aria-expanded', 'false');
        button.addEventListener('click', (event) => {
            if (event.target.closest('a')) return;
            body.hidden = !body.hidden;
            button.setAttribute('aria-expanded', String(!body.hidden));
            if (chevron) {
                chevron.classList.toggle('fa-chevron-down', !body.hidden);
                chevron.classList.toggle('fa-chevron-up', body.hidden);
            }
        });
    });

    document.querySelectorAll('[data-adjust-stock]').forEach((button) => {
        button.addEventListener('click', () => {
            if (typeof window.adjustStock === 'function') {
                window.adjustStock(Number(button.dataset.itemId), button.dataset.sku);
            }
        });
    });
}());
