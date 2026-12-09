{
    const facility = document.querySelector('.booking-list-filters [name="facility"]');
    const turf = document.querySelector('.booking-list-filters [name="turf"]');
    const turfOptions = JSON.parse(document.getElementById('owner-booking-turfs').textContent);

    facility.addEventListener('change', () => {
        const previous = turf.value;
        const options = turfOptions.filter(option => !facility.value || String(option.facility) === facility.value);
        turf.replaceChildren(turf.options[0], ...options.map(option => new Option(option.label, option.id)));
        turf.value = options.some(option => String(option.id) === previous) ? previous : '';
    });
}
