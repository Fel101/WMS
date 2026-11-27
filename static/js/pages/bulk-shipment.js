(function () {
    'use strict';

    document.body.classList.add('form-edit-mode');
    const itemsBody = document.getElementById('itemsBody');
    const optionSource = document.getElementById('bulkInventoryOptions');
    let itemCounter = 0;

    function numberInput(name, value, options) {
        const input = document.createElement('input');
        input.type = 'number';
        input.name = name;
        input.value = value;
        input.className = 'form-control';
        Object.entries(options).forEach(([key, setting]) => input.setAttribute(key, setting));
        return input;
    }

    function calculateTotals() {
        let grandTotal = 0;
        itemsBody.querySelectorAll('tr').forEach((row) => {
            const quantity = Number(row.querySelector('[name="quantity[]"]').value) || 0;
            const weight = Number(row.querySelector('[name="unit_weight[]"]').value) || 0;
            const lineTotal = quantity * weight;
            row.querySelector('[data-line-total]').textContent = lineTotal.toFixed(1);
            grandTotal += lineTotal;
        });
        document.getElementById('grandTotal').textContent = grandTotal.toFixed(1);
        if (grandTotal > 0) {
            document.getElementById('numTrucks').value = Math.max(1, Math.ceil(grandTotal / 45000));
        }
    }

    function addItemRow() {
        const row = document.createElement('tr');
        row.dataset.itemRow = String(itemCounter);

        const indexCell = row.insertCell();
        indexCell.textContent = String(itemCounter + 1);
        indexCell.style.textAlign = 'center';
        indexCell.style.color = 'var(--text-muted)';

        const selectCell = row.insertCell();
        const select = document.createElement('select');
        select.name = 'sku[]';
        select.className = 'form-control';
        Array.from(optionSource.options).forEach((option) => select.appendChild(option.cloneNode(true)));
        selectCell.appendChild(select);

        row.insertCell().appendChild(numberInput('quantity[]', '1', { min: '1' }));
        row.insertCell().appendChild(numberInput('unit_weight[]', '0', { step: 'any' }));
        const totalCell = row.insertCell();
        totalCell.dataset.lineTotal = '';
        totalCell.textContent = '0.0';
        totalCell.style.textAlign = 'right';
        totalCell.style.color = 'var(--accent-blue)';
        totalCell.style.fontWeight = '600';

        const removeCell = row.insertCell();
        const removeButton = document.createElement('button');
        removeButton.type = 'button';
        removeButton.className = 'btn btn-ghost btn-sm';
        removeButton.dataset.removeItem = '';
        removeButton.setAttribute('aria-label', 'Remove item');
        removeButton.style.color = 'var(--accent-red)';
        const icon = document.createElement('i');
        icon.className = 'fas fa-times';
        removeButton.appendChild(icon);
        removeCell.appendChild(removeButton);

        const itemName = document.createElement('input');
        itemName.type = 'hidden';
        itemName.name = 'item_name[]';
        itemName.className = 'item-name-hidden';
        row.appendChild(itemName);
        itemsBody.appendChild(row);
        itemCounter += 1;
    }

    itemsBody.addEventListener('change', (event) => {
        const row = event.target.closest('tr');
        if (!row) return;
        if (event.target.matches('select[name="sku[]"]')) {
            const option = event.target.selectedOptions[0];
            row.querySelector('.item-name-hidden').value = option?.dataset.name || '';
            row.querySelector('[name="unit_weight[]"]').value = option?.dataset.weight || '0';
        }
        calculateTotals();
    });
    itemsBody.addEventListener('input', calculateTotals);
    itemsBody.addEventListener('click', (event) => {
        const button = event.target.closest('[data-remove-item]');
        if (!button) return;
        button.closest('tr').remove();
        calculateTotals();
    });

    document.getElementById('addItemButton').addEventListener('click', addItemRow);
    document.getElementById('consignee_preset').addEventListener('change', (event) => {
        const option = event.target.selectedOptions[0];
        if (!option?.value) return;
        document.querySelector('[name="consignee_name"]').value = option.value;
        document.querySelector('[name="consignee_address"]').value = option.dataset.address || '';
        document.querySelector('[name="consignee_contact"]').value = option.dataset.contact || '';
    });
    document.getElementById('shipperPreset').addEventListener('change', (event) => {
        const [name = '', address = '', contact = ''] = event.target.value.split('|');
        document.querySelector('[name="shipper_name"]').value = name;
        document.querySelector('[name="shipper_address"]').value = address;
        document.querySelector('[name="shipper_contact"]').value = contact;
    });

    addItemRow();
}());
