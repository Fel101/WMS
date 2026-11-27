(function () {
    'use strict';
    const canvas = document.getElementById('signatureCanvas');
    const form = document.getElementById('confirmForm');
    if (!canvas || !form) return;
    const context = canvas.getContext('2d');
    let drawing = false;
    context.strokeStyle = '#1e3a5f';
    context.lineWidth = 2.5;
    context.lineCap = 'round';

    function position(event) {
        const source = event.touches?.[0] || event;
        const bounds = canvas.getBoundingClientRect();
        return {
            x: (source.clientX - bounds.left) * (canvas.width / bounds.width),
            y: (source.clientY - bounds.top) * (canvas.height / bounds.height),
        };
    }
    function start(event) {
        if (event.cancelable) event.preventDefault();
        drawing = true;
        const point = position(event);
        context.beginPath();
        context.moveTo(point.x, point.y);
    }
    function move(event) {
        if (!drawing) return;
        if (event.cancelable) event.preventDefault();
        const point = position(event);
        context.lineTo(point.x, point.y);
        context.stroke();
    }
    function stop() { drawing = false; }
    canvas.addEventListener('mousedown', start);
    canvas.addEventListener('mousemove', move);
    canvas.addEventListener('mouseup', stop);
    canvas.addEventListener('mouseleave', stop);
    canvas.addEventListener('touchstart', start, { passive: false });
    canvas.addEventListener('touchmove', move, { passive: false });
    canvas.addEventListener('touchend', stop);
    document.getElementById('clearSignatureButton').addEventListener('click', () => {
        context.clearRect(0, 0, canvas.width, canvas.height);
    });
    form.addEventListener('submit', (event) => {
        const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
        const hasSignature = Array.from({ length: pixels.length / 4 }, (_, index) => pixels[index * 4 + 3])
            .some((alpha) => alpha > 0);
        if (!hasSignature) {
            event.preventDefault();
            window.alert('Please sign the canvas before confirming.');
            return;
        }
        document.getElementById('signatureData').value = canvas.toDataURL();
    });
}());
