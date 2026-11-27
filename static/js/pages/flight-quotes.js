(function () {
    'use strict';
    document.querySelectorAll('.quote-booking-form').forEach((form) => {
        form.addEventListener('submit', async (event) => {
            event.preventDefault();
            const response = await fetch(`/travel/from-quote/${form.dataset.quoteId}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json', 'X-CSRFToken': window.CSRF_TOKEN },
                body: JSON.stringify(Object.fromEntries(new FormData(form))),
            });
            const data = await response.json();
            if (data.success) window.location.assign(data.redirect_url);
            else window.alert(data.error || 'Booking failed.');
        });
    });
}());
