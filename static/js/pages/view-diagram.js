(function () {
    'use strict';
    const data = JSON.parse(document.getElementById('view-diagram-data').textContent);
    const printData = JSON.parse(document.getElementById('loader-print-data').textContent);
    const trailer = document.getElementById('trailer');
    const confidenceClass = {
        'Verified reference match': 'confidence-reference',
        'Validated material pattern': 'confidence-pattern',
        'Needs manual review': 'confidence-review',
        'Missing dimensional data': 'confidence-missing'
    };

    function renderConfidence() {
        const status = data.confidence_status || 'Needs manual review';
        const statusElement = document.getElementById('saved-confidence-status');
        const referenceElement = document.getElementById('saved-reference-match');
        statusElement.className = `confidence-status ${
            confidenceClass[status] || 'confidence-review'
        }`;
        statusElement.textContent = status;
        referenceElement.textContent = data.reference_match
            ? `Matched pattern: ${data.reference_match}`
            : 'No exact setup-sheet signature recorded';
    }

    function isCrate(item) {
        return String(item.cls || '').includes('item-crate-');
    }

    function crateColorName(item) {
        const classes = String(item.cls || '');
        if (classes.includes('item-crate-yellow')) return 'YELLOW';
        if (classes.includes('item-crate-orange')) return 'ORANGE';
        if (classes.includes('item-crate-brown')) return 'BROWN';
        if (classes.includes('item-crate-tan')) return 'TAN';
        return 'SHIPPING';
    }

    function normalizeLegacyCrateStacks(items) {
        const groups = new Map();

        items.forEach((item) => {
            if (!isCrate(item) || item.stack_position) return;
            const key = `${Number(item.x) || 0}|${Number(item.y) || 0}|${item.cls || ''}`;
            if (!groups.has(key)) groups.set(key, []);
            groups.get(key).push(item);
        });

        groups.forEach((group) => {
            if (group.length < 2) return;
            group.forEach((item, index) => {
                const isTop = index === group.length - 1;
                item.stack_count = group.length;
                item.stack_position = isTop ? 'top' : 'bottom';
                item.display_name = isTop ? `${group.length} ${crateColorName(item)} CRATES` : '';
            });
        });
    }

    function renderLoaderPrintDiagram() {
        const printTrailer = document.getElementById('print-trailer-horizontal');
        if (!printTrailer || !Array.isArray(printData.diagram_items)) return;
        const scale = 0.5;

        printData.diagram_items.forEach((item) => {
            const classes = String(item.cls || '')
                .split(/\s+/)
                .filter(name => name && name !== 'item-block' && name !== 'item-locked');
            const isStrap = classes.includes('item-strap');
            const element = document.createElement('div');
            element.className = `print-load-item ${classes.join(' ')}`;
            const x = Number(item.x) || 0;
            const y = Number(item.y) || 0;
            const width = Number(item.w) || 0;
            const height = Number(item.h) || 0;

            if (isStrap) {
                element.style.left = `${y * scale}px`;
                element.style.top = '0px';
                element.style.width = `${Math.max(5, height * scale)}px`;
                element.style.height = '153px';
                element.title = `${item.name || 'Load Strap'} at ${(y / 36).toFixed(1)} ft`;
            } else {
                element.style.left = `${y * scale}px`;
                element.style.top = `${Math.max(0, (306 - x - width) * scale)}px`;
                element.style.width = `${Math.max(4, height * scale)}px`;
                element.style.height = `${Math.max(4, width * scale)}px`;

                const label = document.createElement('span');
                label.textContent = String(
                    item.display_name || item.name || item.item_name || 'Equipment'
                ).replace(/\s+/g, ' ').slice(0, 28);
                element.appendChild(label);

                if (item.loading_step) {
                    const badge = document.createElement('b');
                    badge.className = 'print-step-badge';
                    badge.textContent = item.loading_step;
                    element.appendChild(badge);
                }
            }
            printTrailer.appendChild(element);
        });
    }

    if (Array.isArray(data.items)) {
        normalizeLegacyCrateStacks(data.items);
        data.items.forEach((item) => {
            const element = document.createElement('div');
            element.className = item.cls || 'item-block item-generic';
            if (item.stack_position) {
                element.classList.remove('crate-stack-bottom', 'crate-stack-top', 'crate-stack-single');
                element.classList.add(`crate-stack-${item.stack_position}`);
            }
            element.style.left = `${Number(item.x) || 0}px`;
            element.style.top = `${Number(item.y) || 0}px`;
            element.style.width = `${Number(item.w) || 120}px`;
            element.style.height = `${Number(item.h) || 144}px`;
            if (item.stack_position) {
                element.style.zIndex = item.stack_position === 'top' ? '2' : '1';
            }
            const label = document.createElement('span');
            label.className = 'item-label';
            const hasDisplayName = Object.prototype.hasOwnProperty.call(item, 'display_name');
            label.textContent = hasDisplayName
                ? String(item.display_name || '')
                : String(item.name || item.item_name || 'Unknown').slice(0, 32);
            element.appendChild(label);

            const badgeText = item.badge_text || (
                item.stack_position === 'top' && Number(item.stack_count) > 1
                    ? `${Number(item.stack_count)} HIGH`
                    : ''
            );
            if (badgeText) {
                const badge = document.createElement('small');
                badge.className = 'stack-count-badge';
                badge.textContent = badgeText;
                element.appendChild(badge);
            }
            if (item.callout_text) {
                const callout = document.createElement('small');
                callout.className = 'automatic-callout';
                callout.textContent = item.callout_text;
                element.appendChild(callout);
            }
            trailer.appendChild(element);
        });
    }
    renderConfidence();
    renderLoaderPrintDiagram();
    document.getElementById('printDiagramButton').addEventListener('click', () => window.print());
}());
