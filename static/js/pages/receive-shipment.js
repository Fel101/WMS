(function () {
    'use strict';
    document.body.classList.add('form-edit-mode');
    const page = document.getElementById('receiveShipmentPage');
    const fileInput = document.getElementById('photo-upload');
    const preview = document.getElementById('photo-preview');
    const photos = [];
    const dateInput = document.querySelector('input[type="datetime-local"]');
    const now = new Date();
    now.setMinutes(now.getMinutes() - now.getTimezoneOffset());
    if (dateInput && !dateInput.value) dateInput.value = now.toISOString().slice(0, 16);

    function render() {
        preview.replaceChildren();
        photos.forEach((photo, index) => {
            const wrapper = document.createElement('div');
            wrapper.style.cssText = 'position:relative; width:120px; height:90px; border-radius:8px; overflow:hidden; border:1px solid var(--border-color);';
            const link = document.createElement('a');
            link.href = photo.url;
            link.target = '_blank';
            link.rel = 'noopener';
            const image = document.createElement('img');
            image.src = photo.url;
            image.alt = 'Receiving evidence';
            image.style.cssText = 'width:100%; height:100%; object-fit:cover;';
            link.appendChild(image);
            const remove = document.createElement('button');
            remove.type = 'button';
            remove.textContent = '×';
            remove.dataset.removePhoto = String(index);
            remove.style.cssText = 'position:absolute; top:4px; right:4px; width:24px; height:24px; border-radius:50%; background:rgba(0,0,0,0.6); color:white; border:none; cursor:pointer; font-size:12px;';
            wrapper.append(link, remove);
            preview.appendChild(wrapper);
        });
        document.getElementById('photo-evidence-input').value = photos.map((photo) => photo.filename).join('|');
    }

    document.getElementById('uploadPhotosButton').addEventListener('click', async () => {
        if (!fileInput.files.length) return;
        for (const file of fileInput.files) {
            if (file.size > 5 * 1024 * 1024) {
                window.alert(`File too large: ${file.name} (max 5MB)`);
                continue;
            }
            const body = new FormData();
            body.append('photo', file);
            try {
                const response = await fetch(page.dataset.uploadUrl, {
                    method: 'POST', headers: { 'X-CSRFToken': window.CSRF_TOKEN }, body,
                });
                const data = await response.json();
                if (!response.ok || data.error) throw new Error(data.error || 'Upload failed');
                photos.push({ url: data.url, filename: data.filename });
            } catch (error) {
                window.alert(`Upload failed: ${error.message}`);
            }
        }
        fileInput.value = '';
        render();
    });
    preview.addEventListener('click', async (event) => {
        const button = event.target.closest('[data-remove-photo]');
        if (!button) return;
        const index = Number(button.dataset.removePhoto);
        const photo = photos[index];
        const response = await fetch(page.dataset.deleteUrl, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', 'X-CSRFToken': window.CSRF_TOKEN },
            body: JSON.stringify({ filename: photo.filename }),
        });
        if (response.ok) { photos.splice(index, 1); render(); }
    });
}());
