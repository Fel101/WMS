(function () {
    'use strict';

    let itemCounter = 0;
    const itemsBody = document.getElementById('itemsBody');
    const inventoryOptions = document.getElementById('inventoryOptions');
    const grandTotal = document.getElementById('grandTotal');

    function calculateGrandTotal() {
        let total = 0;
        itemsBody.querySelectorAll('tr').forEach((row) => {
            const quantity = parseFloat(row.querySelector('[name="quantity[]"]').value) || 0;
            const unitWeight = parseFloat(row.querySelector('[name="unit_weight[]"]').value) || 0;
            total += quantity * unitWeight;
        });
        grandTotal.textContent = total.toFixed(1);
    }

    function calculateRow(row) {
        const quantity = parseFloat(row.querySelector('[name="quantity[]"]').value) || 0;
        const unitWeight = parseFloat(row.querySelector('[name="unit_weight[]"]').value) || 0;
        row.querySelector('.line-total').textContent = (quantity * unitWeight).toFixed(1);
        calculateGrandTotal();
    }

    function renumberRows() {
        itemsBody.querySelectorAll('tr').forEach((row, index) => {
            row.querySelector('.row-number').textContent = index + 1;
        });
    }

    function addItemRow() {
        const row = document.createElement('tr');
        row.dataset.rowId = itemCounter;
        row.innerHTML = `
            <td class="row-number" style="text-align:center; color:var(--text-muted);"><input type="hidden" name="item_name[]" value=""></td>
            <td><select name="sku[]" class="form-control item-select">${inventoryOptions.innerHTML}</select></td>
            <td><input type="number" name="quantity[]" class="form-control item-value" min="0" value="0"></td>
            <td><input type="number" name="unit_weight[]" class="form-control item-value" step="any" value="0"></td>
            <td class="line-total" style="text-align:right; color:var(--accent-blue); font-weight:600;">0</td>
            <td><button type="button" class="btn btn-ghost btn-sm remove-item" style="color:var(--accent-red);" aria-label="Remove item"><i class="fas fa-times"></i></button></td>
        `;
        itemsBody.appendChild(row);
        itemCounter += 1;
        renumberRows();
    }

    document.body.classList.add('form-edit-mode');
    document.getElementById('addItemButton').addEventListener('click', addItemRow);

    itemsBody.addEventListener('change', (event) => {
        const row = event.target.closest('tr');
        if (!row) return;
        if (event.target.classList.contains('item-select')) {
            const option = event.target.selectedOptions[0];
            row.querySelector('[name="item_name[]"]').value = option.dataset.name || '';
            row.querySelector('[name="unit_weight[]"]').value = option.dataset.weight || 0;
        }
        calculateRow(row);
    });
    itemsBody.addEventListener('input', (event) => {
        if (event.target.classList.contains('item-value')) {
            calculateRow(event.target.closest('tr'));
        }
    });
    itemsBody.addEventListener('click', (event) => {
        const removeButton = event.target.closest('.remove-item');
        if (!removeButton) return;
        removeButton.closest('tr').remove();
        renumberRows();
        calculateGrandTotal();
    });

    document.querySelectorAll('.suggested-route').forEach((link) => {
        link.addEventListener('click', (event) => {
            event.preventDefault();
            document.getElementById('routeCodeInput').value = link.dataset.routeCode;
        });
    });
    document.getElementById('consignee_preset').addEventListener('change', (event) => {
        const option = event.target.selectedOptions[0];
        document.querySelector('[name="consignee_name"]').value = option.value || '';
        document.querySelector('[name="consignee_address"]').value = option.dataset.address || '';
        document.querySelector('[name="consignee_contact"]').value = option.dataset.contact || '';
    });
    document.getElementById('shipper_preset').addEventListener('change', (event) => {
        const parts = event.target.value.split('|');
        document.querySelector('[name="shipper_name"]').value = parts[0] || '';
        document.querySelector('[name="shipper_address"]').value = parts[1] || '';
        document.querySelector('[name="shipper_contact"]').value = parts[2] || '';
    });

    addItemRow();
}());
