/** Let owners add price rows to the form. */

for (const editor of document.querySelectorAll('[data-pricing-editor]')) {
    const addRule = editor.querySelector('[data-add-pricing-row]');
    const rows = editor.querySelector('[data-pricing-rows]');
    const emptyRow = editor.querySelector('template');
    const totalForms = editor.querySelector('[name$="-TOTAL_FORMS"]');
    const maxForms = Number(editor.dataset.maxForms);

    addRule.hidden = Number(totalForms.value) >= maxForms;
    /** Add a price row, update the count, and move to the new row. */
    addRule.addEventListener('click', () => {
        const index = Number(totalForms.value);
        rows.insertAdjacentHTML('beforeend', emptyRow.innerHTML.replaceAll('__prefix__', index));
        totalForms.value = index + 1;
        addRule.hidden = Number(totalForms.value) >= maxForms;
        rows.lastElementChild.querySelector('input').focus();
    });
}
