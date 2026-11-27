(function () {
    'use strict';
    if (!document.getElementById('scanResultPresent')) return;
    function currentScan() { return new URLSearchParams(window.location.search).get('scan'); }
    window.addEventListener('popstate', () => {
        const value = currentScan();
        if (value && typeof window.simulateManualScan === 'function') window.simulateManualScan(value);
    });
    const value = currentScan();
    if (value && typeof window.showResultMessage === 'function') {
        window.showResultMessage({ type: 'text_lookup', value, matched: false, message: `Searched for: '${value}'` });
    }
}());
