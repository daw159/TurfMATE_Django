/** Update the date and turf choices on the report form. */

const period = document.getElementById("id_period");
const start = document.getElementById("id_start");
const end = document.getElementById("id_end");

for (const field of [start, end]) {
    /** Use custom dates when the user edits either date. */
    field.addEventListener("input", () => { period.value = "custom"; });
}

const facility = document.getElementById("id_facility");
const turf = document.getElementById("id_turf");
if (turf) {
    /** Show turfs at the chosen facility and clear any hidden choice. */
    const updateTurfs = () => {
        for (const option of turf.options) {
            const excluded = facility.value && option.value && option.dataset.facility !== facility.value;
            option.hidden = option.disabled = Boolean(excluded);
            if (excluded && option.selected) turf.value = "";
        }
    };
    facility.addEventListener("change", updateTurfs);
    updateTurfs();
}
