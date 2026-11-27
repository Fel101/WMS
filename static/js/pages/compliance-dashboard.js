(function () {
    'use strict';

    const dashboard = document.getElementById('complianceDashboard');
    if (!dashboard) return;

    const documentResults = document.getElementById('compliance_docs_list');
    const historyResults = document.getElementById('compliance_history_list');
    const initialDocuments = documentResults ? documentResults.innerHTML : '';
    const initialHistory = historyResults ? historyResults.innerHTML : '';

    function debounce(callback, delay) {
        let timeoutId;
        return function () {
            clearTimeout(timeoutId);
            timeoutId = setTimeout(callback, delay);
        };
    }

    async function requestJson(url, options) {
        const response = await fetch(url, options);
        let data;
        try {
            data = await response.json();
        } catch (error) {
            throw new Error(`Server returned ${response.status} without JSON`);
        }
        if (!response.ok || data.error) {
            throw new Error(data.error || `Request failed with status ${response.status}`);
        }
        return data;
    }

    function setText(id, value, digits) {
        const element = document.getElementById(id);
        if (!element || value === undefined || value === null) return;
        const numericValue = Number(value);
        element.textContent = digits !== undefined && Number.isFinite(numericValue)
            ? numericValue.toFixed(digits)
            : String(value);
    }

    async function runSimulation() {
        const button = document.getElementById('simulate_button');
        const diagramId = dashboard.dataset.diagramId;
        if (!diagramId) {
            window.alert('Select a shipment and load diagram before running a simulation.');
            return;
        }

        button.disabled = true;
        try {
            const result = await requestJson(`/api/predictive-simulation/${encodeURIComponent(diagramId)}`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/x-www-form-urlencoded',
                    'X-CSRFToken': dashboard.dataset.csrfToken,
                },
                body: new URLSearchParams({
                    vehicle_type: dashboard.dataset.vehicleType || 'standard',
                }),
            });
            const best = result.best_simulation_results || {};
            const resultsPanel = document.getElementById('simulation_results');
            if (resultsPanel) resultsPanel.hidden = false;
            setText('variance', best.load_balance_variance);
            setText('avg_kingpin', best.kingpin_group_lbs, 1);
            setText('avg_tandems', best.tandem_axles_lbs, 1);
            const recommended = document.getElementById('recommended_json');
            if (recommended) {
                recommended.textContent = JSON.stringify(result.recommended_scenario_json || {}, null, 2);
            }
            const recommendations = document.getElementById('simulation_recommendations');
            if (recommendations) {
                recommendations.replaceChildren();
                const messages = Array.isArray(result.recommendation_summary)
                    ? result.recommendation_summary
                    : [result.recommendation_summary].filter(Boolean);
                messages.forEach((message) => {
                    const row = document.createElement('div');
                    row.className = message.toLowerCase().startsWith('warning')
                        ? 'recommendation-item rec-warning'
                        : 'recommendation-item rec-compliant';
                    row.textContent = message;
                    recommendations.appendChild(row);
                });
            }
        } catch (error) {
            window.alert(`Error running simulation: ${error.message}`);
        } finally {
            button.disabled = false;
        }
    }

    async function generateAllCertificates() {
        const button = document.getElementById('generate_certificates_button');
        button.disabled = true;
        try {
            const result = await requestJson('/api/compliance/generate-all', {
                method: 'POST',
                headers: { 'X-CSRFToken': dashboard.dataset.csrfToken },
            });
            if (Array.isArray(result.failures) && result.failures.length > 0) {
                window.alert(`${result.generated_count} certificate(s) generated; ${result.failures.length} failed.`);
                if (result.generated_count > 0) window.location.reload();
                return;
            }
            window.alert(`${result.generated_count} certificate(s) generated successfully.`);
            if (result.generated_count > 0) window.location.reload();
        } catch (error) {
            window.alert(`Error generating certificates: ${error.message}`);
        } finally {
            button.disabled = false;
        }
    }

    function showEmpty(container, message) {
        container.replaceChildren();
        const paragraph = document.createElement('p');
        paragraph.textContent = message;
        container.appendChild(paragraph);
    }

    function renderDocuments(documents, query) {
        if (!Array.isArray(documents) || documents.length === 0) {
            showEmpty(documentResults, `No documents found for "${query}".`);
            return;
        }
        documentResults.replaceChildren();
        documents.forEach((documentRecord) => {
            const row = document.createElement('div');
            row.className = 'recommendation-item rec-compliant';
            row.style.padding = '10px 15px';
            row.style.marginBottom = '8px';

            const bol = document.createElement('strong');
            bol.textContent = documentRecord.bol_number || 'Unknown BOL';
            const details = document.createElement('span');
            details.className = documentRecord.compliance_status === 'PENDING_REVIEW'
                ? 'text-success'
                : '';
            details.textContent = `${documentRecord.doc_type || 'Document'} (${documentRecord.compliance_status || 'UNKNOWN'}) - Expires: ${documentRecord.expires_at || 'N/A'}`;
            row.append(bol, document.createTextNode(' | '), details);
            documentResults.appendChild(row);
        });
    }

    function renderHistory(history, query) {
        if (!Array.isArray(history) || history.length === 0) {
            showEmpty(historyResults, `No history found for "${query}".`);
            return;
        }
        historyResults.replaceChildren();
        history.forEach((historyRecord) => {
            const row = document.createElement('div');
            row.className = 'recommendation-item rec-compliant';
            row.style.padding = '10px 15px';
            row.style.marginBottom = '8px';

            const bol = document.createElement('strong');
            bol.textContent = historyRecord.bol_number || 'Unknown BOL';
            const previous = historyRecord.previous_compliance_score;
            const current = historyRecord.new_compliance_score;
            row.append(
                bol,
                document.createTextNode(` | Score: ${previous ?? 'N/A'} → ${current ?? 'N/A'}`),
            );
            historyResults.appendChild(row);
        });
    }

    async function searchDocuments() {
        const query = document.getElementById('bol_search').value.trim();
        if (!query) {
            documentResults.innerHTML = initialDocuments;
            return;
        }
        try {
            const data = await requestJson(`/api/compliance/documents/${encodeURIComponent(query)}`);
            renderDocuments(data, query);
        } catch (error) {
            showEmpty(documentResults, `Unable to search documents: ${error.message}`);
        }
    }

    async function searchHistory() {
        const query = document.getElementById('history_search').value.trim();
        if (!query) {
            historyResults.innerHTML = initialHistory;
            return;
        }
        try {
            const data = await requestJson(`/api/compliance/history/${encodeURIComponent(query)}`);
            renderHistory(data, query);
        } catch (error) {
            showEmpty(historyResults, `Unable to search history: ${error.message}`);
        }
    }

    const simulateButton = document.getElementById('simulate_button');
    if (simulateButton) simulateButton.addEventListener('click', runSimulation);
    const viewShipmentsButton = document.getElementById('view_shipments_button');
    if (viewShipmentsButton) {
        viewShipmentsButton.addEventListener('click', () => window.location.assign('/shipments'));
    }
    document.getElementById('generate_certificates_button').addEventListener('click', generateAllCertificates);
    document.getElementById('bol_search').addEventListener('input', debounce(searchDocuments, 300));
    document.getElementById('history_search').addEventListener('input', debounce(searchHistory, 300));
}());
