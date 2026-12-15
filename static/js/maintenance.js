/** Keep the turf list in step with the facility on the repair form. */

const facility = document.getElementById("id_facility");
const turf = document.getElementById("id_turf");

if (facility && turf) {
    /** Show turfs at the chosen facility and clear a choice if needed. */
    function filterTurfs(clearSelection) {
        for (const option of turf.options) {
            const outsideFacility = Boolean(option.value && facility.value && option.dataset.facility !== facility.value);
            option.hidden = option.disabled = outsideFacility;
        }
        if (clearSelection && turf.selectedOptions[0]?.hidden) {
            turf.value = "";
        }
    }

    facility.addEventListener("change", () => filterTurfs(true));
    filterTurfs(false);
}
