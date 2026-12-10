const facility = document.getElementById("id_facility");
const turf = document.getElementById("id_turf");

if (facility && turf) {
    function filterTurfs(clearSelection) {
        for (const option of turf.options) {
            option.hidden = Boolean(option.value && facility.value && option.dataset.facility !== facility.value);
        }
        if (clearSelection && turf.selectedOptions[0]?.hidden) {
            turf.value = "";
        }
    }

    facility.addEventListener("change", () => filterTurfs(true));
    filterTurfs(false);
}
