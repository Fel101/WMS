"""
Flight Search Module — Phase 4 (Hybrid Flight Search Widget)

Integrates with SerpAPI's Google Flights engine to search flight prices.
Results are cached in-memory for 15 minutes and stored in the flight_quotes DB table.
"""

import time
import uuid
import requests
from flask import current_app, g


# In-memory cache: {search_key: {"data": [...], "expires_at": timestamp}}
_search_cache = {}
CACHE_TTL = 900  # 15 minutes


def _make_cache_key(origin, destination, departure_date, return_date=None):
    """Create a unique key for caching search results."""
    parts = [origin.upper(), destination.upper(), departure_date]
    if return_date:
        parts.append(return_date)
    return "|".join(parts)


def search_flights(origin, destination, departure_date, return_date=None, trip_type="round-trip"):
    """
    Search flights via SerpAPI Google Flights engine.

    Args:
        origin (str): Origin airport code (e.g., 'IND')
        destination (str): Destination airport code (e.g., 'FLL')
        departure_date (str): Departure date in YYYY-MM-DD format
        return_date (str, optional): Return date in YYYY-MM-DD format
        trip_type (str): 'round-trip' or 'one-way'

    Returns:
        dict: {"success": bool, "data": [...], "error": str}
            data is a list of flight dicts with keys:
                airline, flight_number, departure_time, arrival_time,
                duration, stops, price, cabin_class, outbound_date, return_date
    """
    cache_key = _make_cache_key(origin, destination, departure_date, return_date)

    # Check in-memory cache first
    if cache_key in _search_cache:
        entry = _search_cache[cache_key]
        if time.time() < entry["expires_at"]:
            return {"success": True, "data": entry["data"], "cached": True}
        else:
            del _search_cache[cache_key]

    # Check database for recent cached results (within TTL)
    try:
        db = g.get('db', None)
        if db is None:
            from app import get_db
            db = get_db()
        recent = db.execute(
            """SELECT * FROM flight_quotes WHERE departure_airport = ? AND arrival_airport = ?
               AND departure_date = ? AND searched_at > datetime('now', '-15 minutes')
               ORDER BY cost ASC""",
            (origin.upper(), destination.upper(), departure_date)
        ).fetchall()
        if recent:
            data = [dict(r) for r in recent]
            _search_cache[cache_key] = {"data": data, "expires_at": time.time() + CACHE_TTL}
            return {"success": True, "data": data, "cached": True}
    except Exception:
        pass  # Fall through to API call

    api_key = current_app.config.get('SERPAPI_API_KEY', '')
    if not api_key:
        return {"success": False, "error": "SerpAPI key not configured. Set SERPAPI_API_KEY environment variable."}

    params = {
        'engine': 'google_flights',
        'departure_id': origin.upper(),
        'arrival_id': destination.upper(),
        'outbound_date': departure_date,
        'type': trip_type,
        'currency': 'USD',
        'hl': 'en',
    }

    if return_date:
        params['return_date'] = return_date

    try:
        resp = requests.get(
            'https://serpapi.com/search',
            params=params,
            headers={'User-Agent': 'WMS/1.0'},
            timeout=30
        )
        resp.raise_for_status()
        data = resp.json()

        # Parse Google Flights results into our format
        flights = _parse_flights(data)

        if not flights:
            return {"success": True, "data": [], "cached": False, "message": "No flights found for these dates."}

        # Cache the result
        _search_cache[cache_key] = {"data": flights, "expires_at": time.time() + CACHE_TTL}

        return {"success": True, "data": flights, "cached": False}

    except requests.exceptions.Timeout:
        return {"success": False, "error": "Search timed out. Please try again."}
    except requests.exceptions.RequestException as e:
        return {"success": False, "error": f"API error: {str(e)}"}
    except Exception as e:
        return {"success": False, "error": f"Unexpected error: {str(e)}"}


def _parse_flights(data):
    """Parse SerpAPI Google Flights response into our flight quote format."""
    flights = []

    # Try to get offers from the response
    offers = data.get('offers', []) or data.get('flights', []) or []

    for offer in offers:
        # Each offer may have legs (outbound/return)
        legs = offer.get('legs', [])
        if not legs:
            continue

        outbound_leg = legs[0] if len(legs) > 0 else {}
        return_leg = legs[1] if len(legs) > 1 else None

        # Get the price from the offer level
        price = offer.get('price') or offer.get('lowest_price', '')

        for leg in [outbound_leg]:
            carriers = leg.get('carriers', {})
            marketing_carrier = carriers.get('marketing', {}) or {}
            airline_name = marketing_carrier.get('name', '')
            flight_number = marketing_carrier.get('flight_number', '')

            departure_airport = (leg.get('departure_airport', {}) or {}).get('id', '')
            arrival_airport = (leg.get('arrival_airport', {}) or {}).get('id', '')
            departure_time = leg.get('departure', '').replace(' ', 'T') if leg.get('departure') else ''
            arrival_time = leg.get('arrival', '').replace(' ', 'T') if leg.get('arrival') else ''
            duration = leg.get('duration_in_minutes', 0)

            # Count stops
            stop_ids = leg.get('stop_ids', []) or []
            num_stops = len(stop_ids) if isinstance(stop_ids, list) else 0

            flights.append({
                'airline': airline_name,
                'flight_number': flight_number,
                'departure_airport': departure_airport,
                'arrival_airport': arrival_airport,
                'departure_time': departure_time,
                'arrival_time': arrival_time,
                'duration_minutes': duration,
                'stops': num_stops,
                'price': price,
                'cabin_class': 'economy',
                'outbound_date': leg.get('date', ''),
            })

        # Add return flight if round trip
        if return_leg:
            carriers = return_leg.get('carriers', {})
            marketing_carrier = carriers.get('marketing', {}) or {}
            airline_name = marketing_carrier.get('name', '')
            flight_number = marketing_carrier.get('flight_number', '')

            departure_airport = (return_leg.get('departure_airport', {}) or {}).get('id', '')
            arrival_airport = (return_leg.get('arrival_airport', {}) or {}).get('id', '')
            departure_time = return_leg.get('departure', '').replace(' ', 'T') if return_leg.get('departure') else ''
            arrival_time = return_leg.get('arrival', '').replace(' ', 'T') if return_leg.get('arrival') else ''
            duration = return_leg.get('duration_in_minutes', 0)

            stop_ids = return_leg.get('stop_ids', []) or []
            num_stops = len(stop_ids) if isinstance(stop_ids, list) else 0

            flights.append({
                'airline': airline_name,
                'flight_number': flight_number,
                'departure_airport': departure_airport,
                'arrival_airport': arrival_airport,
                'departure_time': departure_time,
                'arrival_time': arrival_time,
                'duration_minutes': duration,
                'stops': num_stops,
                'price': price,  # Same price as outbound (round trip)
                'cabin_class': 'economy',
                'outbound_date': return_leg.get('date', ''),
            })

    # If no structured offers found, try alternative parsing from google_flights_results
    if not flights:
        results = data.get('google_flights_results', {}) or {}
        outbound = results.get('outbound', []) or []
        for item in outbound:
            price = item.get('price', '')
            legs_list = item.get('legs', [])
            for leg in legs_list[:1]:  # Just the first leg per flight option
                carriers = leg.get('carriers', {})
                marketing = (carriers.get('marketing', {})) or {}
                flights.append({
                    'airline': marketing.get('name', ''),
                    'flight_number': marketing.get('flight_number', ''),
                    'departure_airport': (leg.get('origin', {}) or {}).get('id', ''),
                    'arrival_airport': (leg.get('destination', {}) or {}).get('id', ''),
                    'departure_time': leg.get('departure', '').replace(' ', 'T') if leg.get('departure') else '',
                    'arrival_time': leg.get('arrival', '').replace(' ', 'T') if leg.get('arrival') else '',
                    'duration_minutes': leg.get('duration_in_minutes', 0),
                    'stops': len(leg.get('stop_ids', []) or []),
                    'price': price,
                    'cabin_class': 'economy',
                    'outbound_date': item.get('date', ''),
                })

    return flights


def _parse_cost(value):
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.replace('$', '').replace(',', '').strip())
        except ValueError:
            return None
    return None


def store_quotes(search_id, quotes_data):
    """Store search results in the flight_quotes database table."""
    try:
        from app import get_db
        db = get_db()
        stored_quotes = []
        for q in quotes_data:
            cost = _parse_cost(q.get('price'))
            cursor = db.execute(
                """INSERT INTO flight_quotes (search_id, departure_airport, arrival_airport,
                   departure_date, airline, flight_number, cost, cabin_class, stops)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    search_id,
                    q.get('departure_airport', ''),
                    q.get('arrival_airport', ''),
                    q.get('outbound_date', ''),
                    q.get('airline', ''),
                    q.get('flight_number', ''),
                    cost,
                    q.get('cabin_class', 'economy'),
                    q.get('stops', 0),
                )
            )
            stored_quote = dict(q)
            stored_quote['id'] = cursor.lastrowid
            stored_quote['cost'] = cost
            stored_quotes.append(stored_quote)
        db.commit()
        return stored_quotes
    except Exception as e:
        current_app.logger.error(f"Error storing flight quotes: {e}")
        return []


def get_quotes_by_search_id(search_id):
    """Retrieve all stored quotes for a given search ID."""
    try:
        from app import get_db
        db = get_db()
        rows = db.execute(
            "SELECT * FROM flight_quotes WHERE search_id = ? ORDER BY cost ASC",
            (search_id,)
        ).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        return []
