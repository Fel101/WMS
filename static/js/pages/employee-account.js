(function () {
    'use strict';
    const button = document.getElementById('generatePasswordButton');
    if (!button) return;
    button.addEventListener('click', () => {
        const characters = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789!@#$%';
        const values = new Uint32Array(12);
        window.crypto.getRandomValues(values);
        document.getElementById('password').value = Array.from(values, (value) => characters[value % characters.length]).join('');
        const original = button.textContent;
        button.textContent = 'Generated!';
        button.style.color = 'var(--accent-green)';
        window.setTimeout(() => { button.textContent = original; button.style.color = ''; }, 1500);
    });
}());
