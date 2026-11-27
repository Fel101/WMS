    const shipmentId = document.currentScript.dataset.shipmentId;
    const canvas = document.getElementById('sig-canvas');
    const ctx = canvas.getContext('2d');
    let isDrawing = false;
    let lastX = 0;
    let lastY = 0;

    canvas.addEventListener('mousedown', startDrawing);
    canvas.addEventListener('mousemove', draw);
    canvas.addEventListener('mouseup', stopDrawing);
    canvas.addEventListener('mouseout', stopDrawing);

    canvas.addEventListener('touchstart', handleTouchStart, {passive: false});
    canvas.addEventListener('touchmove', handleTouchMove, {passive: false});
    canvas.addEventListener('touchend', stopDrawing);

    function getCoords(e) {
        if (e.touches && e.touches.length > 0) {
            const rect = canvas.getBoundingClientRect();
            return [e.touches[0].clientX - rect.left, e.touches[0].clientY - rect.top];
        }
        return [e.offsetX, e.offsetY];
    }

    function handleTouchStart(e) {
        e.preventDefault();
        const [x, y] = getCoords(e);
        isDrawing = true;
        [lastX, lastY] = [x, y];
    }

    function handleTouchMove(e) {
        e.preventDefault();
        const [x, y] = getCoords(e);
        if (!isDrawing) return;
        ctx.beginPath();
        ctx.moveTo(lastX, lastY);
        ctx.lineTo(x, y);
        ctx.strokeStyle = '#000';
        ctx.lineWidth = 2;
        ctx.lineCap = 'round';
        ctx.stroke();
        [lastX, lastY] = [x, y];
    }

    function startDrawing(e) {
        isDrawing = true;
        [lastX, lastY] = [e.offsetX, e.offsetY];
    }

    function draw(e) {
        if (!isDrawing) return;
        ctx.beginPath();
        ctx.moveTo(lastX, lastY);
        ctx.lineTo(e.offsetX, e.offsetY);
        ctx.strokeStyle = '#000';
        ctx.lineWidth = 2;
        ctx.lineCap = 'round';
        ctx.stroke();
        [lastX, lastY] = [e.offsetX, e.offsetY];
    }

    function stopDrawing() {
        isDrawing = false;
    }

    function clearSignature() {
        ctx.clearRect(0, 0, canvas.width, canvas.height);
    }

    function saveSignature() {
        const blank = document.createElement('canvas');
        blank.width = canvas.width;
        blank.height = canvas.height;
        if (canvas.toDataURL() === blank.toDataURL()) {
            alert('Please sign before saving.');
            return;
        }

        const dataUrl = canvas.toDataURL('image/png');
        fetch(`/shipment/${shipmentId}/sign`, {
            method: 'POST',
            headers: {'Content-Type': 'application/json', 'X-CSRFToken': window.CSRF_TOKEN},
            body: JSON.stringify({signature: dataUrl})
        }).then(res => res.json()).then(data => {
            if (data.success) {
                window.location.reload();
            } else {
                alert('Error saving signature');
            }
        });
    }

    document.getElementById('clearBolSignatureButton')?.addEventListener('click', clearSignature);
    document.getElementById('saveBolSignatureButton')?.addEventListener('click', saveSignature);
    document.getElementById('printBolButton')?.addEventListener('click', () => window.print());
