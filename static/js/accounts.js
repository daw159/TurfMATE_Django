/** Show or hide passwords and give feedback while users type. */

for (const button of document.querySelectorAll('.auth-password-toggle')) {
    const input = document.getElementById(button.getAttribute('aria-controls'));
    input.spellcheck = false;
    input.setAttribute('autocapitalize', 'none');
    button.hidden = false;
    /** Switch between showing and hiding the password. */
    button.addEventListener('click', () => {
        const show = input.type === 'password';
        input.type = show ? 'text' : 'password';
        const action = show ? 'Hide' : 'Show';
        button.textContent = action;
        button.setAttribute('aria-label', action + ' ' + button.dataset.passwordLabel);
    });
}

const requirements = document.querySelector('[data-password-rules]');
if (requirements) {
    const password = document.getElementById(requirements.dataset.passwordRules);
    const confirmation = document.getElementById(requirements.dataset.confirmField);
    const match = document.getElementById(confirmation.id + '_helptext');

    /** Show which password rules pass and if the two passwords match. */
    function updateFeedback() {
        const value = password.value;
        for (const rule of requirements.querySelectorAll('[data-password-check]:not([data-password-check="server"])')) {
            let state = '';
            if (value && rule.dataset.passwordCheck === 'length') {
                state = [...value].length >= Number(rule.dataset.minLength) ? 'met' : 'unmet';
            } else if (value) {
                // Leave ambiguous Unicode numbers to Django's isdigit() check.
                if (!/\P{Decimal_Number}/u.test(value)) state = 'unmet';
                else if (/[^\p{Number}]/u.test(value)) state = 'met';
                else state = 'server';
            }
            if (rule.dataset.state === state) continue;
            rule.dataset.state = state;
            rule.querySelector('.auth-check-icon').textContent = {met: '✓', unmet: '!', server: '·'}[state] ?? '·';
            rule.querySelector('[data-check-status]').textContent = {met: 'Met', unmet: 'Not met', server: 'Checked on submit'}[state] ?? '';
        }

        const state = !confirmation.value ? '' : value === confirmation.value ? 'met' : 'unmet';
        if (match.dataset.state !== state) {
            match.dataset.state = state;
            match.textContent = {met: 'Passwords match.', unmet: 'Passwords do not match.'}[state] ?? '';
        }
    }

    password.addEventListener('input', updateFeedback);
    confirmation.addEventListener('input', updateFeedback);
    updateFeedback();
}
