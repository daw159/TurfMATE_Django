/** Help users pick booking times and see the price. */

/** Ask the server for booking data and report any error. */
async function bookingData(endpoint, params, signal) {
    const url = new URL(endpoint, location.href);
    url.search = new URLSearchParams(params);
    const response = await fetch(url, {signal, headers: {Accept: 'application/json'}});
    if (!response.headers.get('content-type')?.includes('application/json')) {
        throw new Error('Could not load booking information. Refresh the page and try again.');
    }
    const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    return data;
}

for (const form of document.querySelectorAll('[data-booking-form]')) {
    const start = form.elements.start_at;
    const end = form.elements.end_at;
    const turf = form.elements.turf;
    const submit = form.querySelector('[data-book-submit]');
    const quoteText = form.querySelector('[data-quote-text]');
    const duration = form.querySelector('[data-booking-duration]');
    const initialQuoteText = quoteText.textContent;
    let quoteRequest;

    /** Show the latest price and length for the chosen times. */
    async function updateQuote() {
        quoteRequest?.abort();
        duration.textContent = '';
        if (submit) submit.disabled = true;
        quoteText.textContent = initialQuoteText;
        if (!start.value || !end.value || (turf && !turf.value)) return;

        const controller = new AbortController();
        quoteRequest = controller;
        const params = {start_at: start.value, end_at: end.value};
        if (turf) params.turf = turf.value;
        quoteText.textContent = 'Checking availability and price…';
        try {
            const data = await bookingData(form.dataset.quoteUrl, params, controller.signal);
            if (controller.signal.aborted) return;
            const total = Number(data.total).toLocaleString('en-PK', {
                minimumFractionDigits: 2, maximumFractionDigits: 2,
            });
            quoteText.textContent = `Estimated total PKR ${total}`;
            duration.textContent = `Duration ${data.duration_minutes} min`;
            if (submit) submit.disabled = false;
        } catch (error) {
            if (!controller.signal.aborted) quoteText.textContent = error.message;
        }
    }

    for (const input of [start, end, turf]) input?.addEventListener('input', updateQuote);
    if (!form.dataset.slotsUrl) {
        updateQuote();
        continue;
    }

    const dateRow = form.querySelector('[data-booking-date-row]');
    const date = form.querySelector('#booking-date');
    const tabs = form.querySelector('[data-booking-tabs]');
    const quickTab = tabs.querySelector('#quick-tab');
    const customTab = tabs.querySelector('#custom-tab');
    const quickPanel = form.querySelector('#quick-panel');
    const customPanel = form.querySelector('#custom-panel');
    const grid = form.querySelector('#booking-slots');
    const notice = form.querySelector('#booking-slot-message');
    const labels = {available: 'Available', pending: 'Pending', booked: 'Booked', past: 'Past', maintenance: 'Maintenance'};
    let slots = [];
    let slotsRequest;
    let anchor = null;

    /** Load the hours for the chosen day and show which are free. */
    async function loadSlots() {
        slotsRequest?.abort();
        anchor = null;
        slots = [];
        grid.replaceChildren();
        start.value = '';
        end.value = '';
        updateQuote();
        if (!date.value) {
            notice.textContent = 'Choose a booking date.';
            return;
        }
        const controller = new AbortController();
        slotsRequest = controller;
        notice.textContent = 'Loading available time slots…';
        try {
            const data = await bookingData(form.dataset.slotsUrl, {date: date.value}, controller.signal);
            if (controller.signal.aborted) return;
            slots = data.slots;
            for (const [index, slot] of slots.entries()) {
                const button = document.createElement('button');
                const label = document.createElement('small');
                button.type = 'button';
                button.className = 'booking-slot';
                button.dataset.slot = index;
                button.dataset.status = slot.status;
                button.disabled = slot.status !== 'available';
                button.setAttribute('aria-pressed', 'false');
                label.textContent = labels[slot.status];
                button.append(slot.label, label);
                grid.append(button);
            }
            notice.textContent = slots.some(slot => slot.status === 'available') ? '' : 'No hourly slots are available on this date.';
        } catch (error) {
            if (!controller.signal.aborted) notice.textContent = error.message;
        }
    }

    /** Pick up to 12 free hours in a row and update the price. */
    grid.addEventListener('click', event => {
        const button = event.target.closest('[data-slot]');
        if (!button || button.disabled) return;
        const index = Number(button.dataset.slot);
        const first = Math.min(anchor ?? index, index);
        const last = Math.max(anchor ?? index, index);
        if (last - first + 1 > 12 || slots.slice(first, last + 1).some(slot => slot.status !== 'available')) {
            notice.textContent = 'Select up to 12 consecutive available hours.';
            return;
        }
        anchor = anchor === null ? index : null;
        start.value = slots[first].start_at;
        end.value = slots[last].end_at;
        notice.textContent = '';
        [...grid.children].forEach((slot, i) => {
            const selected = i >= first && i <= last;
            slot.setAttribute('aria-pressed', selected);
            slot.querySelector('small').textContent = selected ? 'Selected' : labels[slot.dataset.status];
        });
        updateQuote();
    });

    /** Switch between picking hours from the list and entering times by hand. */
    function setMethod(quick) {
        quickTab.setAttribute('aria-selected', quick);
        customTab.setAttribute('aria-selected', !quick);
        quickTab.tabIndex = quick ? 0 : -1;
        customTab.tabIndex = quick ? -1 : 0;
        quickPanel.hidden = dateRow.hidden = !quick;
        customPanel.hidden = quick;
        if (quick) {
            if (start.value) date.value = start.value.slice(0, 10);
            loadSlots();
        } else {
            slotsRequest?.abort();
            updateQuote();
        }
    }

    tabs.hidden = false;
    date.addEventListener('input', loadSlots);
    /** Open the booking tab the user clicks. */
    tabs.addEventListener('click', event => {
        const tab = event.target.closest('[role=tab]');
        if (tab && tab.getAttribute('aria-selected') === 'false') setMethod(tab === quickTab);
    });
    /** Use the arrow keys to switch between booking tabs. */
    tabs.addEventListener('keydown', event => {
        if (!['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
        event.preventDefault();
        const quick = event.target === customTab;
        setMethod(quick);
        (quick ? quickTab : customTab).focus();
    });
    setMethod(!start.value && !end.value);
}
