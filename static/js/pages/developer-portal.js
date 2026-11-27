// Tab switching
    function switchTab(tabId, btn) {
        document.querySelectorAll('.tab-content').forEach(t => t.style.display = 'none');
        document.querySelectorAll('#tab-' + tabId).forEach(t => t.style.display = 'block');
        document.querySelectorAll('.filter-bar:first-of-type .filter-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
    }

    // Documentation switching
    function switchDoc(docId, btn) {
        document.querySelectorAll('.doc-content').forEach(d => d.style.display = 'none');
        document.getElementById('doc-' + docId).style.display = 'block';
        btn.parentElement.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
    }

    // Simple markdown to HTML converter for docs
    function toMarkdown(text) {
        if (!text) return '';
        return text
            .replace(/^### (.+)$/gm, '<h3 style="color:var(--accent-blue); margin:1rem 0 0.5rem;">$1</h3>')
            .replace(/^## (.+)$/gm, '<h2 style="color:var(--accent-blue); margin:1.5rem 0 0.75rem;">$1</h2>')
            .replace(/^# (.+)$/gm, '<h1 style="color:var(--accent-blue); margin:1.5rem 0 0.75rem;">$1</h1>')
            .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
            .replace(/\*(.+?)\*/g, '<em>$1</em>')
            .replace(/`([^`]+)`/g, '<code style="background:var(var(--bg-raised)); padding:0.15rem 0.4rem; border-radius:4px; font-size:0.9em;">$1</code>')
            .replace(/^- (.+)$/gm, '<li style="margin-left:1.5rem; color:var(--text-secondary);">• $1</li>')
            .replace(/\n/g, '<br>');
    }

    function formatBytes(bytes) {
        if (!bytes && bytes !== 0) return '';
        const mb = bytes / 1024 / 1024;
        return `${mb.toFixed(2)} MB`;
    }

    function setBackupStatus(message, isError = false) {
        const el = document.getElementById('backup-status');
        if (!el) return;
        el.innerHTML = message ? `<span class="badge ${isError ? 'badge-red' : 'badge-green'}">${message}</span>` : '';
    }

    function renderBackupActivity(activity) {
        const el = document.getElementById('backup-activity');
        if (!el) return;
        if (!activity || !activity.length) {
            el.innerHTML = '<div style="color:var(--text-muted); font-size:0.85rem;">No recent backup validation or restore activity.</div>';
            return;
        }
        el.innerHTML = `
            <div style="font-size:0.78rem; text-transform:uppercase; color:var(--text-muted); font-weight:700; margin-bottom:0.5rem;">Recent Backup Activity</div>
            <div style="display:grid; gap:0.5rem;">
                ${activity.map(item => {
                    const ok = item.action === 'database.backup_validated' || item.action === 'database.restore_completed';
                    const label = item.action
                        .replace('database.', '')
                        .replace(/_/g, ' ')
                        .replace(/\b\w/g, ch => ch.toUpperCase());
                    const details = item.error
                        ? `Error: ${escapeHtml(item.error)}`
                        : item.safety_backup
                            ? `Safety copy: ${escapeHtml(item.safety_backup)}`
                            : item.migrations_applied && item.migrations_applied.length
                                ? `Migrations: ${item.migrations_applied.map(escapeHtml).join(', ')}`
                                : 'No migrations needed';
                    return `
                        <div style="display:flex; justify-content:space-between; gap:1rem; flex-wrap:wrap; padding:0.65rem 0.75rem; border:1px solid var(--border-color); border-radius:var(--radius-md); background:var(--bg-primary);">
                            <div>
                                <span class="badge ${ok ? 'badge-green' : 'badge-red'}">${label}</span>
                                <code style="margin-left:0.5rem;">${escapeHtml(item.filename)}</code>
                                <div style="color:var(--text-muted); font-size:0.78rem; margin-top:0.35rem;">${details}</div>
                            </div>
                            <div style="color:var(--text-muted); font-size:0.78rem; text-align:right;">
                                <div>${escapeHtml(item.created_at)}</div>
                                <div>${escapeHtml(item.actor_username)}</div>
                            </div>
                        </div>
                    `;
                }).join('')}
            </div>
        `;
    }

    async function loadBackups() {
        const tbody = document.getElementById('backup-list');
        if (!tbody) return;
        tbody.innerHTML = '<tr><td colspan="4" style="color:var(--text-muted);">Loading backups...</td></tr>';
        setBackupStatus('');
        renderBackupActivity([]);
        try {
            const resp = await fetch('/api/backups');
            const data = await resp.json();
            if (!resp.ok || !data.success) throw new Error(data.error || 'Failed to load backups');
            if (data.status) {
                setBackupStatus(`${data.status.message}${data.status.age_hours !== null ? ` (${data.status.age_hours} hours old)` : ''}`, !data.status.ok);
            }
            renderBackupActivity(data.activity || []);
            if (!data.backups.length) {
                tbody.innerHTML = '<tr><td colspan="4" style="color:var(--text-muted);">No backup files found.</td></tr>';
                return;
            }
            tbody.innerHTML = data.backups.map(b => `
                <tr>
                    <td><code>${b.filename}</code></td>
                    <td>${b.modified_at}</td>
                    <td>${formatBytes(b.size_bytes)}</td>
                    <td>
                        <button class="action-btn" data-backup-action="validate" data-filename="${escapeHtml(b.filename)}"><i class="fas fa-check"></i> Validate</button>
                        <button class="action-btn danger" data-backup-action="restore" data-filename="${escapeHtml(b.filename)}"><i class="fas fa-rotate-left"></i> Restore</button>
                    </td>
                </tr>
            `).join('');
        } catch (err) {
            tbody.innerHTML = '<tr><td colspan="4" style="color:var(--accent-red);">Failed to load backups.</td></tr>';
            setBackupStatus(err.message, true);
        }
    }

    async function validateBackup(filename) {
        setBackupStatus(`Validating ${filename}...`);
        try {
            const resp = await fetch(`/api/backups/${encodeURIComponent(filename)}/validate`, {
                method: 'POST',
                headers: { 'X-CSRFToken': window.CSRF_TOKEN || '' }
            });
            const data = await resp.json();
            if (!resp.ok || !data.success) throw new Error(data.error || 'Validation failed');
            const migrations = data.migrations_applied && data.migrations_applied.length
                ? ` Migrations applied in temp DB: ${data.migrations_applied.join(', ')}.`
                : '';
            setBackupStatus(`Backup validated successfully.${migrations}`);
            loadBackups();
        } catch (err) {
            setBackupStatus(err.message, true);
        }
    }

    async function restoreBackup(filename) {
        const ok = confirm(`Restore ${filename}? WMS will validate into a temporary database first and create a pre-restore safety copy of the current database.`);
        if (!ok) return;
        setBackupStatus(`Restoring ${filename}...`);
        try {
            const resp = await fetch(`/api/backups/${encodeURIComponent(filename)}/restore`, {
                method: 'POST',
                headers: { 'X-CSRFToken': window.CSRF_TOKEN || '' }
            });
            const data = await resp.json();
            if (!resp.ok || !data.success) throw new Error(data.error || 'Restore failed');
            setBackupStatus(`Restore complete. Safety copy: ${data.safety_backup || 'none'}`);
            loadBackups();
        } catch (err) {
            setBackupStatus(err.message, true);
        }
    }

    function escapeHtml(value) {
        return String(value ?? '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;')
            .replace(/'/g, '&#039;');
    }

    const portalActions = {
        'load-audit': loadAuditLogs,
        'clear-audit': clearAuditFilters,
        'load-scans': loadScanActivity,
        'clear-scans': clearScanFilters,
        'load-backups': loadBackups,
    };
    document.addEventListener('click', (event) => {
        const tab = event.target.closest('[data-portal-tab]');
        if (tab) {
            switchTab(tab.dataset.portalTab, tab);
            if (tab.dataset.load === 'audit') loadAuditLogs();
            if (tab.dataset.load === 'scans') loadScanActivity();
            if (tab.dataset.load === 'backups') loadBackups();
        }
        const doc = event.target.closest('[data-portal-doc]');
        if (doc) switchDoc(doc.dataset.portalDoc, doc);
        const action = event.target.closest('[data-portal-action]');
        if (action) portalActions[action.dataset.portalAction]?.();
        const backup = event.target.closest('[data-backup-action]');
        if (backup?.dataset.backupAction === 'validate') validateBackup(backup.dataset.filename);
        if (backup?.dataset.backupAction === 'restore') restoreBackup(backup.dataset.filename);
    });

    function setAuditStatus(message, isError = false) {
        const el = document.getElementById('audit-status');
        if (!el) return;
        el.innerHTML = message ? `<span class="badge ${isError ? 'badge-red' : 'badge-green'}">${escapeHtml(message)}</span>` : '';
    }

    function auditQueryParams() {
        const params = new URLSearchParams();
        [
            ['actor', 'audit-actor'],
            ['action', 'audit-action'],
            ['entity_type', 'audit-entity-type'],
            ['date_from', 'audit-date-from'],
            ['date_to', 'audit-date-to'],
            ['limit', 'audit-limit']
        ].forEach(([name, id]) => {
            const value = document.getElementById(id)?.value?.trim();
            if (value) params.set(name, value);
        });
        return params.toString();
    }

    async function loadAuditLogs() {
        const tbody = document.getElementById('audit-log-list');
        if (!tbody) return;
        tbody.innerHTML = '<tr><td colspan="5" style="color:var(--text-muted);">Loading audit logs...</td></tr>';
        setAuditStatus('');
        try {
            const query = auditQueryParams();
            const resp = await fetch(`/api/audit-logs${query ? '?' + query : ''}`);
            const rows = await resp.json();
            if (!resp.ok) throw new Error(rows.error || 'Failed to load audit logs');
            if (!rows.length) {
                tbody.innerHTML = '<tr><td colspan="5" style="color:var(--text-muted);">No audit logs matched these filters.</td></tr>';
                return;
            }
            tbody.innerHTML = rows.map(row => {
                const actor = row.actor_username || row.actor_id || 'system';
                const entity = [row.entity_type, row.entity_id].filter(Boolean).join(':') || '-';
                const details = [row.before_json ? 'before' : '', row.after_json ? 'after' : ''].filter(Boolean).join(' / ') || '-';
                return `
                    <tr>
                        <td style="font-size:0.8rem; color:var(--text-muted);">${escapeHtml((row.created_at || '').slice(0, 19))}</td>
                        <td><strong>${escapeHtml(actor)}</strong><div style="font-size:0.75rem; color:var(--text-muted);">${escapeHtml(row.actor_role || '')}</div></td>
                        <td><span class="badge badge-blue">${escapeHtml(row.action)}</span></td>
                        <td><code>${escapeHtml(entity)}</code></td>
                        <td>
                            <details>
                                <summary style="cursor:pointer; color:var(--accent-blue);">${escapeHtml(details)}</summary>
                                <pre style="white-space:pre-wrap; word-break:break-word; margin-top:0.5rem; color:var(--text-secondary);">${escapeHtml(JSON.stringify({before: parseJson(row.before_json), after: parseJson(row.after_json)}, null, 2))}</pre>
                            </details>
                        </td>
                    </tr>
                `;
            }).join('');
            setAuditStatus(`${rows.length} audit log entr${rows.length === 1 ? 'y' : 'ies'} loaded.`);
        } catch (err) {
            tbody.innerHTML = '<tr><td colspan="5" style="color:var(--accent-red);">Failed to load audit logs.</td></tr>';
            setAuditStatus(err.message, true);
        }
    }

    function parseJson(value) {
        if (!value) return null;
        try {
            return JSON.parse(value);
        } catch {
            return value;
        }
    }

    function clearAuditFilters() {
        ['audit-actor', 'audit-action', 'audit-entity-type', 'audit-date-from', 'audit-date-to'].forEach(id => {
            const el = document.getElementById(id);
            if (el) el.value = '';
        });
        const limit = document.getElementById('audit-limit');
        if (limit) limit.value = 100;
        loadAuditLogs();
    }

    function scanQueryParams() {
        const params = new URLSearchParams();
        [['actor', 'scan-actor'], ['result_type', 'scan-result-type'], ['date_from', 'scan-date-from'], ['date_to', 'scan-date-to']].forEach(([name, id]) => {
            const value = document.getElementById(id)?.value?.trim();
            if (value) params.set(name, value);
        });
        return params.toString();
    }

    async function loadScanActivity() {
        const tbody = document.getElementById('scan-activity-list');
        const status = document.getElementById('scan-status');
        if (!tbody) return;
        tbody.innerHTML = '<tr><td colspan="5" style="color:var(--text-muted);">Loading scanner activity...</td></tr>';
        try {
            const query = scanQueryParams();
            const response = await fetch(`/api/scanning/activity${query ? '?' + query : ''}`);
            const rows = await response.json();
            if (!response.ok) throw new Error(rows.error || 'Failed to load scanner activity');
            if (!rows.length) {
                tbody.innerHTML = '<tr><td colspan="5" style="color:var(--text-muted);">No scans matched these filters.</td></tr>';
            } else {
                tbody.innerHTML = rows.map(row => {
                    const resultClass = row.success ? 'badge-green' : 'badge-amber';
                    const link = row.matched_entity_type === 'shipment' && row.matched_entity_id
                        ? `<a href="/shipment/${encodeURIComponent(row.matched_entity_id)}" class="action-btn">Shipment</a>`
                        : row.receiving_log_id ? `<a href="/receiving_logs" class="action-btn">Receiving log</a>` : '-';
                    return `<tr><td>${escapeHtml((row.created_at || '').slice(0, 19))}</td><td>${escapeHtml(row.actor_username)}</td><td><code>${escapeHtml(row.scan_value || '')}</code></td><td><span class="badge ${resultClass}">${escapeHtml(row.result_type || 'unknown')}</span><div style="font-size:0.75rem; color:var(--text-muted);">${escapeHtml(row.message || '')}</div></td><td>${link}</td></tr>`;
                }).join('');
            }
            if (status) status.innerHTML = `<span class="badge badge-green">${rows.length} scan${rows.length === 1 ? '' : 's'} loaded.</span>`;
        } catch (error) {
            tbody.innerHTML = '<tr><td colspan="5" style="color:var(--accent-red);">Failed to load scanner activity.</td></tr>';
            if (status) status.innerHTML = `<span class="badge badge-red">${escapeHtml(error.message)}</span>`;
        }
    }

    function clearScanFilters() {
        ['scan-actor', 'scan-result-type', 'scan-date-from', 'scan-date-to'].forEach(id => {
            const element = document.getElementById(id);
            if (element) element.value = '';
        });
        loadScanActivity();
    }


    // Convert markdown content on load
    window.addEventListener('DOMContentLoaded', () => {
        const readmeEl = document.getElementById('readme-content');
        const usageEl = document.getElementById('usage-content');

        if (readmeEl) readmeEl.innerHTML = toMarkdown(readmeEl.textContent);
        if (usageEl) usageEl.innerHTML = toMarkdown(usageEl.textContent);
    });
