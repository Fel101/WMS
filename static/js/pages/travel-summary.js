function openEditModal(bookingId) {
    document.getElementById('editForm').action = '/travel/' + bookingId + '/update';
    document.getElementById('editModal').style.display = 'flex';
}
function closeEditModal() {
    document.getElementById('editModal').style.display = 'none';
}

document.getElementById('editModal').addEventListener('click', function(e) {
    if (e.target === this) closeEditModal();
});
document.addEventListener('keydown', function(e) {
    if (e.key === 'Escape') closeEditModal();
});

// ============================================================
// Flight Search Widget Functions
// ============================================================

function openFlightSearchModal() {
    document.getElementById('flightSearchModal').style.display = 'flex';
    // Set default dates: today for departure, +7 days for return
    const today = new Date().toISOString().split('T')[0];
    const nextWeek = new Date(Date.now() + 7 * 86400000).toISOString().split('T')[0];
    document.getElementById('searchDepDate').value = today;
    document.getElementById('searchRetDate').value = nextWeek;
}

let flightOptions = [];

function closeFlightSearchModal() {
    document.getElementById('flightSearchModal').style.display = 'none';
    // Reset results view
    document.getElementById('flightSearchResults').style.display = 'none';
    document.getElementById('flightSearchLoading').style.display = 'none';
}

async function searchFlights(event) {
    event.preventDefault();

    const origin = document.getElementById('searchOrigin').value.trim().toUpperCase();
    const destination = document.getElementById('searchDestination').value.trim().toUpperCase();
    const depDate = document.getElementById('searchDepDate').value;
    const retDate = document.getElementById('searchRetDate').value || null;

    if (!origin || !destination || !depDate) {
        alert('Please fill in origin, destination, and departure date.');
        return false;
    }

    // Show loading state
    document.getElementById('flightSearchLoading').style.display = 'block';
    document.getElementById('flightSearchResults').style.display = 'none';
    document.getElementById('searchBtn').disabled = true;
    document.getElementById('searchBtn').innerHTML = '<i class="fas fa-spinner fa-spin"></i> Searching...';

    try {
        const csrfToken = window.CSRF_TOKEN || '';
        const resp = await fetch('/api/flights/search', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': csrfToken,
            },
            body: JSON.stringify({
                origin: origin,
                destination: destination,
                departure_date: depDate,
                return_date: retDate,
                trip_type: retDate ? 'round-trip' : 'one-way',
            }),
        });

        const data = await resp.json();

        if (!data.success) {
            alert(data.error || 'Search failed.');
            closeFlightSearchModal();
            return false;
        }

        // Show results
        document.getElementById('flightSearchLoading').style.display = 'none';
        document.getElementById('flightSearchResults').style.display = 'block';

        if (data.message) {
            document.getElementById('flightSearchMsg').textContent = data.message;
        } else {
            document.getElementById('flightSearchMsg').textContent = `Found ${data.flights.length} flight options`;
        }

        const tbody = document.getElementById('flightResultsBody');
        tbody.innerHTML = '';

        if (data.flights.length === 0) {
            tbody.innerHTML = '<tr><td colspan="7" style="text-align: center; color: var(--text-muted);">No flights found for these dates.</td></tr>';
            return false;
        }

        // Sort by price ascending
        const sorted = [...data.flights].sort((a, b) => (parseFloat(a.price) || 999999) - (parseFloat(b.price) || 999999));
        flightOptions = sorted;

        for (const [flightIndex, f] of sorted.entries()) {
            const price = parseFloat(f.price);
            const priceStr = price ? `$${price.toFixed(0)}` : '—';
            const stopsText = f.stops === 0 ? '<span class="badge badge-success">Nonstop</span>' : `${f.stops} stop(s)`;

            tbody.innerHTML += `
                <tr>
                    <td>${f.airline || '—'}</td>
                    <td><small class="text-muted">${f.flight_number || '—'}</small></td>
                    <td>${f.departure_airport || '?'} → ${f.arrival_airport || '?'}</td>
                    <td>
                        <div>${f.outbound_date || f.departure_date || '—'}</div>
                        <small class="text-muted">${formatTime(f.departure_time)} — ${formatTime(f.arrival_time)}</small>
                    </td>
                    <td>${stopsText}</td>
                    <td style="font-weight: 700; color: var(--accent-green);">${priceStr}</td>
                    <td><button type="button" class="btn btn-sm btn-primary" data-book-flight-index="${flightIndex}">Book</button></td>
                </tr>
            `;
        }

    } catch (err) {
        alert('Search error: ' + err.message);
        closeFlightSearchModal();
    } finally {
        document.getElementById('searchBtn').disabled = false;
        document.getElementById('searchBtn').innerHTML = '<i class="fas fa-search"></i> Search Flights';
    }

    return false;
}

function formatTime(t) {
    if (!t) return '—';
    // Handle ISO format (T separator) or space-separated
    const parts = t.replace('T', ' ').split(' ');
    return parts[1] || parts[0] || '—';
}

let currentFlightQuote = null;

function openBookFlight(flight) {
    currentFlightQuote = flight;
    document.getElementById('bookQuoteId').value = flight.id || '';
    document.getElementById('bookAirline').textContent = flight.airline || 'Unknown Airline';
    const price = parseFloat(flight.price);
    document.getElementById('bookPrice').textContent = price ? `$${price.toFixed(0)}` : '—';
    document.getElementById('bookRoute').textContent = `${flight.departure_airport || '?'} → ${flight.arrival_airport || '?'}`;
    document.getElementById('bookDates').textContent = flight.outbound_date || flight.departure_date || '';
    document.getElementById('bookFlightModal').style.display = 'flex';
}

function closeBookFlightModal() {
    document.getElementById('bookFlightModal').style.display = 'none';
    currentFlightQuote = null;
}

async function bookSelectedFlight(event) {
    event.preventDefault();

    const employeeId = document.getElementById('bookEmployee').value;
    const routeCode = document.getElementById('bookRouteCode').value;
    const tripType = document.getElementById('bookTripType').value;

    if (!employeeId) {
        alert('Please select an employee.');
        return false;
    }

    try {
        const csrfToken = window.CSRF_TOKEN || '';
        const resp = await fetch(`/travel/from-quote/${currentFlightQuote.id}`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': csrfToken,
            },
            body: JSON.stringify({
                employee_id: parseInt(employeeId),
                route_code: routeCode,
                trip_type: tripType,
            }),
        });

        const data = await resp.json();

        if (!data.success) {
            alert(data.error || 'Booking failed.');
            return false;
        }

        closeBookFlightModal();
        closeFlightSearchModal();
        // Reload page to show updated bookings
        window.location.reload();

    } catch (err) {
        alert('Booking error: ' + err.message);
    }

    return false;
}

// Close modals on overlay click and Escape key
document.getElementById('flightSearchModal').addEventListener('click', function(e) {
    if (e.target === this) closeFlightSearchModal();
});
document.getElementById('bookFlightModal').addEventListener('click', function(e) {
    if (e.target === this) closeBookFlightModal();
});

document.getElementById('openFlightSearchButton')?.addEventListener('click', openFlightSearchModal);
document.querySelectorAll('[data-close-edit-modal]').forEach(button => button.addEventListener('click', closeEditModal));
document.querySelectorAll('[data-close-flight-search]').forEach(button => button.addEventListener('click', closeFlightSearchModal));
document.querySelectorAll('[data-close-book-flight]').forEach(button => button.addEventListener('click', closeBookFlightModal));
document.getElementById('flightSearchForm')?.addEventListener('submit', searchFlights);
document.getElementById('bookFlightForm')?.addEventListener('submit', bookSelectedFlight);
document.getElementById('flightResultsBody')?.addEventListener('click', event => {
    const button = event.target.closest('[data-book-flight-index]');
    if (button) openBookFlight(flightOptions[Number(button.dataset.bookFlightIndex)]);
});
