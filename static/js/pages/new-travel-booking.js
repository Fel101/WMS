(function () {
    'use strict';
    const tripType = document.getElementById('trip_type');
    const returnFields = document.getElementById('returnFields');
    function update() { returnFields.style.display = tripType.value === 'return' ? 'block' : 'none'; }
    tripType.addEventListener('change', update);
    update();
}());
