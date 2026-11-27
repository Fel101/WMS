window.CSRF_TOKEN = document.querySelector('meta[name="csrf-token"]')?.content || '';

// Filter functionality for inventory page
        function filterInventory(category) {
            const rows = document.querySelectorAll('.inventory-row');
            rows.forEach(row => {
                if (category === 'all' || row.dataset.category === category) {
                    row.style.display = '';
                } else {
                    row.style.display = 'none';
                }
            });

            // Add tap feedback to filter button on mobile — remove after animation
            const btn = document.querySelector(`.filter-btn[onclick*="${category}"]`);
            if (btn && window.innerWidth <= 640) {
                btn.classList.add('just-active');
                setTimeout(() => btn.classList.remove('just-active'), 350);
            }
        }

        function searchInventory(query) {
            const rows = document.querySelectorAll('.inventory-row');
            query = query.toLowerCase();
            rows.forEach(row => {
                const text = row.textContent.toLowerCase();
                row.style.display = text.includes(query) ? '' : 'none';
            });
        }

        // Update stock via AJAX
        function updateStock(itemId, qtyChange, notes) {
            fetch(`/update-stock/${itemId}`, {
                method: 'POST',
                headers: {'Content-Type': 'application/x-www-form-urlencoded'},
                body: `qty_change=${encodeURIComponent(qtyChange)}&notes=${encodeURIComponent(notes || '')}`
            })
            .then(r => r.json())
            .then(data => {
                if (data.success) {
                    location.reload();
                } else {
                    alert('Error updating stock');
                }
            });
        }

        // Update shipment status via AJAX
        function updateStatus(shipmentId, newStatus) {
            if (!newStatus) return;
            const body = new URLSearchParams();
            body.set('status', newStatus);

            fetch(`/shipment/${shipmentId}/status`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/x-www-form-urlencoded',
                    'X-CSRFToken': window.CSRF_TOKEN || ''
                },
                body: body.toString()
            })
            .then(r => r.json())
            .then(data => {
                if (data.success) {
                    location.reload();
                } else if (data.override_available && Array.isArray(data.issues)) {
                    const reason = prompt(`Pickup compliance check failed:\n\n- ${data.issues.join('\n- ')}\n\nEnter a manager override reason to continue, or cancel to leave the status unchanged.`);
                    if (!reason) return;
                    body.set('override_compliance', '1');
                    body.set('override_reason', reason);
                    return fetch(`/shipment/${shipmentId}/status`, {
                        method: 'POST',
                        headers: {
                            'Content-Type': 'application/x-www-form-urlencoded',
                            'X-CSRFToken': window.CSRF_TOKEN || ''
                        },
                        body: body.toString()
                    })
                    .then(r => r.json())
                    .then(overrideData => {
                        if (overrideData.success) {
                            location.reload();
                        } else {
                            alert(overrideData.error || 'Override failed');
                        }
                    });
                } else {
                    alert(data.error || 'Error updating status');
                }
            });
        }

        // Delete shipment with confirmation
        function deleteShipment(shipmentId) {
            if (confirm('Are you sure? This will restore all items to inventory.')) {
                fetch(`/shipment/${shipmentId}/delete`, {
                    method: 'POST',
                    headers: {'X-CSRFToken': window.CSRF_TOKEN || ''}
                })
                    .then(r => {
                        if (!r.ok) throw new Error('Delete failed (HTTP ' + r.status + ')');
                        location.reload();
                    })
                    .catch(e => alert('Delete error: ' + e.message));
            }
        }

        // Stock modal
        let currentItemId = null;
        function adjustStock(itemId, sku) {
            currentItemId = itemId;
            document.getElementById('stockModal').style.display = 'flex';
            document.getElementById('stockQtyChange').value = '';
            document.getElementById('stockNote').value = '';
        }

        function closeModal() {
            document.getElementById('stockModal').style.display = 'none';
        }

        function confirmStockUpdate() {
            const qty = parseInt(document.getElementById('stockQtyChange').value) || 0;
            const note = document.getElementById('stockNote').value;
            updateStock(currentItemId, qty, note);
        }

        document.getElementById('stockModal')?.addEventListener('click', function(e) {
            if (e.target === this) closeModal();
        });

        // Toggle sidebar on mobile (slide in/out)
        function toggleSidebar() {
            const sidebar = document.getElementById('sidebar');
            const backdrop = document.getElementById('sidebarBackdrop');

            if (window.innerWidth <= 1024) {
                const isOpen = sidebar.classList.contains('open');
                if (isOpen) {
                    sidebar.classList.remove('open');
                    backdrop.classList.remove('show');
                } else {
                    sidebar.classList.add('open');
                    backdrop.classList.add('show');
                }
            }
        }

        // Close sidebar on mobile when clicking outside
        document.addEventListener('click', function(e) {
            const sidebar = document.getElementById('sidebar');
            const toggle = document.querySelector('.mobile-toggle');
            if (window.innerWidth <= 1024 && sidebar.classList.contains('open') && !sidebar.contains(e.target) && !toggle.contains(e.target)) {
                sidebar.classList.remove('open');
                document.getElementById('sidebarBackdrop').classList.remove('show');
            }
        });

        // Close sidebar on ESC key (mobile only)
        document.addEventListener('keydown', function(e) {
            if (e.key === 'Escape' && window.innerWidth <= 1024) {
                const sidebar = document.getElementById('sidebar');
                if (sidebar.classList.contains('open')) {
                    sidebar.classList.remove('open');
                    document.getElementById('sidebarBackdrop').classList.remove('show');
                }
            }
        });

        // Mobile table card labels - inject data-label attributes on mobile
        function initMobileCards() {
            if (window.innerWidth > 640) return; // Only for small screens

            const tables = document.querySelectorAll('table.mobile-cards');
            tables.forEach(table => {
                const ths = Array.from(table.querySelectorAll('thead th')).map(th =>
                    th.textContent.trim().replace(/\*/g, '').replace(/<[^>]+>/g, '')
                );

                table.querySelectorAll('tbody tr').forEach(row => {
                    row.querySelectorAll('td').forEach((td, i) => {
                        if (ths[i] && !td.hasAttribute('data-label')) {
                            td.setAttribute('data-label', ths[i]);
                        }
                    });
                });
            });
        }

        // Initialize mobile cards on load and resize
        document.addEventListener('DOMContentLoaded', function() {
            initMobileCards();
        });
        window.addEventListener('resize', function() {
            if (window.innerWidth <= 640) {
                initMobileCards();
            }
        });

        const sharedActions = {
            'toggle-sidebar': () => toggleSidebar(),
            'close-stock-modal': () => closeModal(),
            'confirm-stock-update': () => confirmStockUpdate(),
            'add-memory-note': () => window.addMemoryNote?.(),
        };

        document.addEventListener('click', function(e) {
            const actionElement = e.target.closest('[data-action]');
            if (!actionElement) return;
            const handler = sharedActions[actionElement.dataset.action];
            if (handler) handler(actionElement);
        });

        document.addEventListener('click', function(e) {
            const deleteButton = e.target.closest('[data-delete-shipment]');
            if (deleteButton) deleteShipment(Number(deleteButton.dataset.deleteShipment));
        });

        document.addEventListener('keydown', function(e) {
            if ((e.key === 'Enter' || e.key === ' ') && e.target.matches('[role="button"][data-action]')) {
                e.preventDefault();
                e.target.click();
            }
        });

        document.addEventListener('submit', function(e) {
            const form = e.target.closest('form[data-confirm]');
            if (form && !window.confirm(form.dataset.confirm)) e.preventDefault();
        });
