/**
 * Hospital Management System — Dashboard Interactions
 */

document.addEventListener("DOMContentLoaded", () => {
    const sidebar = document.getElementById("sidebar");
    const overlay = document.getElementById("sidebar-overlay");
    const menuToggle = document.getElementById("menu-toggle");
    const sidebarClose = document.getElementById("sidebar-close");

    const currentDateEl = document.getElementById("current-date");
    const noticeBanner = document.getElementById("module-notice");
    const noticeText = document.getElementById("module-notice-text");
    const noticeClose = document.getElementById("module-notice-close");

    const searchInput = document.getElementById("appointment-search");
    const statusFilter = document.getElementById("status-filter");
    const resetFiltersBtn = document.getElementById("reset-filters");
    const visibleCountEl = document.getElementById("visible-count");
    const noFilterResultsRow = document.getElementById("no-filter-results");
    const appointmentRows = Array.from(document.querySelectorAll(".appointment-row"));

    // 1. Display formatted current date in the top navigation bar
    if (currentDateEl) {
        const now = new Date();
        currentDateEl.textContent = now.toLocaleDateString("en-US", {
            weekday: "short",
            day: "numeric",
            month: "short",
            year: "numeric",
        });
    }

    // 2. Responsive sidebar drawer controls
    function openSidebar() {
        if (!sidebar || !overlay) return;
        sidebar.classList.add("is-open");
        overlay.classList.add("is-visible");
        if (menuToggle) {
            menuToggle.setAttribute("aria-expanded", "true");
        }
    }

    function closeSidebar() {
        if (!sidebar || !overlay) return;
        sidebar.classList.remove("is-open");
        overlay.classList.remove("is-visible");
        if (menuToggle) {
            menuToggle.setAttribute("aria-expanded", "false");
        }
    }

    if (menuToggle) {
        menuToggle.addEventListener("click", openSidebar);
    }

    if (sidebarClose) {
        sidebarClose.addEventListener("click", closeSidebar);
    }

    if (overlay) {
        overlay.addEventListener("click", closeSidebar);
    }

    document.addEventListener("keydown", (event) => {
        if (event.key === "Escape") {
            closeSidebar();
        }
    });

    // 3. Smooth section navigation & closing drawer on mobile
    document.querySelectorAll("[data-scroll-target]").forEach((link) => {
        link.addEventListener("click", () => {
            closeSidebar();
        });
    });

    // 4. Notice banner for planned sidebar modules
    document.querySelectorAll("[data-coming-soon]").forEach((button) => {
        button.addEventListener("click", () => {
            const moduleName = button.getAttribute("data-coming-soon") || "This";
            if (noticeBanner && noticeText) {
                noticeText.textContent = `${moduleName} module will be built in the next step.`;
                noticeBanner.hidden = false;
            }
            closeSidebar();
        });
    });

    if (noticeClose && noticeBanner) {
        noticeClose.addEventListener("click", () => {
            noticeBanner.hidden = true;
        });
    }

    // 5. Client-side search & status filter for Recent Appointments
    function applyAppointmentFilters() {
        const query = searchInput ? searchInput.value.trim().toLowerCase() : "";
        const selectedStatus = statusFilter ? statusFilter.value : "all";
        let visibleCount = 0;

        appointmentRows.forEach((row) => {
            const rowSearchText = row.dataset.search || "";
            const rowStatus = row.dataset.status || "";

            const matchesSearch = query === "" || rowSearchText.includes(query);
            const matchesStatus =
                selectedStatus === "all" || rowStatus === selectedStatus;

            const isVisible = matchesSearch && matchesStatus;
            row.hidden = !isVisible;

            if (isVisible) {
                visibleCount += 1;
            }
        });

        if (visibleCountEl) {
            const total = appointmentRows.length;
            visibleCountEl.textContent = `Showing ${visibleCount} of ${total} recent appointments`;
        }

        if (noFilterResultsRow) {
            noFilterResultsRow.hidden = !(
                appointmentRows.length > 0 && visibleCount === 0
            );
        }
    }

    if (searchInput) {
        searchInput.addEventListener("input", applyAppointmentFilters);
    }

    if (statusFilter) {
        statusFilter.addEventListener("change", applyAppointmentFilters);
    }

    if (resetFiltersBtn) {
        resetFiltersBtn.addEventListener("click", () => {
            if (searchInput) searchInput.value = "";
            if (statusFilter) statusFilter.value = "all";
            applyAppointmentFilters();
        });
    }

    // Shared helper: live table search filter
    function setupLiveSearchFilter({ inputId, rowSelector, countId, emptyRowId, label }) {
        const inputEl = document.getElementById(inputId);
        const countEl = document.getElementById(countId);
        const emptyRowEl = document.getElementById(emptyRowId);
        const rows = Array.from(document.querySelectorAll(rowSelector));

        if (!inputEl || rows.length === 0) return;

        inputEl.addEventListener("input", () => {
            const query = inputEl.value.trim().toLowerCase();
            let visibleCount = 0;

            rows.forEach((row) => {
                const text = row.dataset.search || "";
                const isVisible = query === "" || text.includes(query);
                row.hidden = !isVisible;
                if (isVisible) {
                    visibleCount += 1;
                }
            });

            if (countEl) {
                countEl.textContent = `Showing ${visibleCount} of ${rows.length} ${label}`;
            }

            if (emptyRowEl) {
                emptyRowEl.hidden = visibleCount > 0;
            }
        });
    }

    // Shared helper: validate phone & email
    function validateContactFields(phone, email, errors) {
        const digitsOnly = phone.replace(/\D/g, "");
        const phoneRegex = /^[0-9+\-\s()]{7,15}$/;
        if (!phone) {
            errors.push("Phone number is required.");
        } else if (!phoneRegex.test(phone) || digitsOnly.length < 7) {
            errors.push("Phone number must be 7 to 15 characters with valid digits.");
        }

        const emailRegex = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
        if (email) {
            if (email.length > 100) {
                errors.push("Email address must be 100 characters or fewer.");
            } else if (!emailRegex.test(email)) {
                errors.push("Please enter a valid email address.");
            }
        }
    }

    // Shared helper: render validation errors safely
    function renderFormErrors(container, errors, event) {
        if (errors.length === 0) {
            container.hidden = true;
            return;
        }
        event.preventDefault();
        container.replaceChildren();

        const title = document.createElement("strong");
        title.textContent = "Please fix the following errors:";
        container.appendChild(title);

        const list = document.createElement("ul");
        list.className = "error-list";
        errors.forEach((msg) => {
            const li = document.createElement("li");
            li.textContent = msg;
            list.appendChild(li);
        });
        container.appendChild(list);
        container.hidden = false;
        container.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }

    // 6. Instant live filtering on Patients and Doctors pages
    setupLiveSearchFilter({
        inputId: "patient-search",
        rowSelector: ".patient-row",
        countId: "patient-visible-count",
        emptyRowId: "no-patient-filter-results",
        label: "patients",
    });

    setupLiveSearchFilter({
        inputId: "doctor-search",
        rowSelector: ".doctor-row",
        countId: "doctor-visible-count",
        emptyRowId: "no-doctor-filter-results",
        label: "doctors",
    });

    // 7. Client-side validation for Patient registration / edit form
    const patientForm = document.getElementById("patient-form");
    const formClientError = document.getElementById("form-client-error");

    if (patientForm && formClientError) {
        patientForm.addEventListener("submit", (event) => {
            const name = (document.getElementById("patient_name")?.value || "").trim();
            const dob = (document.getElementById("date_of_birth")?.value || "").trim();
            const gender = (document.getElementById("gender")?.value || "").trim();
            const phone = (document.getElementById("phone")?.value || "").trim();
            const email = (document.getElementById("email")?.value || "").trim();
            const address = (document.getElementById("address")?.value || "").trim();

            const errors = [];

            if (!name) {
                errors.push("Patient name is required.");
            } else if (name.length > 100) {
                errors.push("Patient name must be 100 characters or fewer.");
            }

            if (!dob) {
                errors.push("Date of birth is required.");
            } else {
                const todayStr = new Date().toISOString().split("T")[0];
                if (dob > todayStr) {
                    errors.push("Date of birth cannot be in the future.");
                }
            }

            if (!gender) {
                errors.push("Gender is required.");
            }

            validateContactFields(phone, email, errors);

            if (address.length > 255) {
                errors.push("Address must be 255 characters or fewer.");
            }

            renderFormErrors(formClientError, errors, event);
        });
    }

    // 8. Client-side validation for Doctor registration / edit form
    const doctorForm = document.getElementById("doctor-form");
    const doctorFormClientError = document.getElementById("doctor-form-client-error");

    if (doctorForm && doctorFormClientError) {
        doctorForm.addEventListener("submit", (event) => {
            const name = (document.getElementById("doctor_name")?.value || "").trim();
            const specialty = (document.getElementById("specialty")?.value || "").trim();
            const deptId = (document.getElementById("dept_id")?.value || "").trim();
            const phone = (document.getElementById("doctor_phone")?.value || "").trim();
            const email = (document.getElementById("doctor_email")?.value || "").trim();

            const errors = [];

            if (!name) {
                errors.push("Doctor name is required.");
            } else if (name.length > 100) {
                errors.push("Doctor name must be 100 characters or fewer.");
            }

            if (!specialty) {
                errors.push("Specialty is required.");
            } else if (specialty.length > 100) {
                errors.push("Specialty must be 100 characters or fewer.");
            }

            if (!deptId) {
                errors.push("Department is required.");
            }

            validateContactFields(phone, email, errors);

            renderFormErrors(doctorFormClientError, errors, event);
        });
    }

    // 9. Instant live search + status filter on Appointments management page
    const apptManageSearch = document.getElementById("appt-manage-search");
    const apptManageStatus = document.getElementById("appt-manage-status");
    const apptManageCount = document.getElementById("appt-manage-visible-count");
    const noApptManageResults = document.getElementById("no-appt-manage-results");
    const apptManageRows = Array.from(document.querySelectorAll(".appt-manage-row"));

    function applyApptManageFilters() {
        if (apptManageRows.length === 0) return;

        const query = apptManageSearch ? apptManageSearch.value.trim().toLowerCase() : "";
        const selectedStatus = apptManageStatus ? apptManageStatus.value : "all";
        let visibleCount = 0;

        apptManageRows.forEach((row) => {
            const text = row.dataset.search || "";
            const rowStatus = row.dataset.status || "";
            const matchesSearch = query === "" || text.includes(query);
            const matchesStatus =
                selectedStatus === "all" || rowStatus === selectedStatus;

            const isVisible = matchesSearch && matchesStatus;
            row.hidden = !isVisible;
            if (isVisible) {
                visibleCount += 1;
            }
        });

        if (apptManageCount) {
            apptManageCount.textContent = `Showing ${visibleCount} of ${apptManageRows.length} appointments`;
        }

        if (noApptManageResults) {
            noApptManageResults.hidden = visibleCount > 0;
        }
    }

    if (apptManageSearch) {
        apptManageSearch.addEventListener("input", applyApptManageFilters);
    }

    if (apptManageStatus) {
        apptManageStatus.addEventListener("change", applyApptManageFilters);
    }

    // 10. Client-side validation for Appointment booking form
    const appointmentForm = document.getElementById("appointment-form");
    const apptFormClientError = document.getElementById("appointment-form-client-error");

    if (appointmentForm && apptFormClientError) {
        appointmentForm.addEventListener("submit", (event) => {
            const patientId = (document.getElementById("appt_patient_id")?.value || "").trim();
            const doctorId = (document.getElementById("appt_doctor_id")?.value || "").trim();
            const apptDate = (document.getElementById("appointment_date")?.value || "").trim();
            const reason = (document.getElementById("reason")?.value || "").trim();
            const status = (document.getElementById("appt_status")?.value || "").trim();

            const errors = [];

            if (!patientId) {
                errors.push("Please select a patient.");
            }
            if (!doctorId) {
                errors.push("Please select a doctor.");
            }
            if (!apptDate) {
                errors.push("Please choose an appointment date and time.");
            }
            if (!reason) {
                errors.push("Appointment reason is required.");
            } else if (reason.length > 255) {
                errors.push("Appointment reason must be 255 characters or fewer.");
            }
            if (!["Scheduled", "Completed", "Cancelled"].includes(status)) {
                errors.push("Status must be Scheduled, Completed, or Cancelled.");
            }

            renderFormErrors(apptFormClientError, errors, event);
        });
    }

    // 11. Instant live search + status filter on Admissions management page
    const admManageSearch = document.getElementById("adm-manage-search");
    const admManageStatus = document.getElementById("adm-manage-status");
    const admManageCount = document.getElementById("adm-manage-visible-count");
    const noAdmManageResults = document.getElementById("no-adm-manage-results");
    const admManageRows = Array.from(document.querySelectorAll(".adm-manage-row"));

    function applyAdmManageFilters() {
        if (admManageRows.length === 0) return;

        const query = admManageSearch ? admManageSearch.value.trim().toLowerCase() : "";
        const selectedStatus = admManageStatus ? admManageStatus.value : "all";
        let visibleCount = 0;

        admManageRows.forEach((row) => {
            const text = row.dataset.search || "";
            const rowStatus = row.dataset.status || "";
            const matchesSearch = query === "" || text.includes(query);
            const matchesStatus =
                selectedStatus === "all" || rowStatus === selectedStatus;

            const isVisible = matchesSearch && matchesStatus;
            row.hidden = !isVisible;
            if (isVisible) {
                visibleCount += 1;
            }
        });

        if (admManageCount) {
            admManageCount.textContent = `Showing ${visibleCount} of ${admManageRows.length} admissions`;
        }

        if (noAdmManageResults) {
            noAdmManageResults.hidden = visibleCount > 0;
        }
    }

    if (admManageSearch) {
        admManageSearch.addEventListener("input", applyAdmManageFilters);
    }

    if (admManageStatus) {
        admManageStatus.addEventListener("change", applyAdmManageFilters);
    }

    // 12. Admissions form rules & client-side validation
    const admissionForm = document.getElementById("admission-form");
    const admFormClientError = document.getElementById("admission-form-client-error");
    const admStatusSelect = document.getElementById("adm_status");
    const admAdmitDateInput = document.getElementById("admit_date");
    const admDischargeInput = document.getElementById("discharge_date");
    const admDischargeRequiredMark = document.getElementById("discharge-required-mark");
    const admDischargeHint = document.getElementById("discharge-hint");

    function syncAdmissionFormDischargeState() {
        if (!admStatusSelect || !admDischargeInput) return;

        const isDischarged = admStatusSelect.value === "Discharged";
        if (isDischarged) {
            admDischargeInput.disabled = false;
            admDischargeInput.required = true;
            if (admAdmitDateInput && admAdmitDateInput.value) {
                admDischargeInput.min = admAdmitDateInput.value;
            } else {
                admDischargeInput.removeAttribute("min");
            }
            if (admDischargeRequiredMark) admDischargeRequiredMark.hidden = false;
            if (admDischargeHint) {
                admDischargeHint.textContent =
                    "Required when status is Discharged (on or after Admit Date).";
            }
        } else {
            admDischargeInput.value = "";
            admDischargeInput.disabled = true;
            admDischargeInput.required = false;
            admDischargeInput.removeAttribute("min");
            if (admDischargeRequiredMark) admDischargeRequiredMark.hidden = true;
            if (admDischargeHint) {
                admDischargeHint.textContent =
                    "Cleared automatically while status is Admitted.";
            }
        }
    }

    if (admStatusSelect && admDischargeInput) {
        syncAdmissionFormDischargeState();
        admStatusSelect.addEventListener("change", syncAdmissionFormDischargeState);
        if (admAdmitDateInput) {
            admAdmitDateInput.addEventListener("change", syncAdmissionFormDischargeState);
        }
        if (admissionForm) {
            admissionForm.addEventListener("reset", () => {
                setTimeout(syncAdmissionFormDischargeState, 0);
            });
        }
    }

    if (admissionForm && admFormClientError) {
        admissionForm.addEventListener("submit", (event) => {
            const patientId = (document.getElementById("adm_patient_id")?.value || "").trim();
            const ward = (document.getElementById("ward")?.value || "").trim();
            const bedNumber = (document.getElementById("bed_number")?.value || "").trim();
            const admitDate = (admAdmitDateInput?.value || "").trim();
            const status = (admStatusSelect?.value || "").trim();
            const dischargeDate = (admDischargeInput?.value || "").trim();

            const errors = [];

            if (!patientId) {
                errors.push("Please select a patient.");
            }
            if (!ward) {
                errors.push("Ward is required.");
            } else if (ward.length > 100) {
                errors.push("Ward must be 100 characters or fewer.");
            }
            if (!bedNumber) {
                errors.push("Bed number is required.");
            } else if (bedNumber.length > 20) {
                errors.push("Bed number must be 20 characters or fewer.");
            }
            if (!admitDate) {
                errors.push("Admission date is required.");
            }
            if (!["Admitted", "Discharged"].includes(status)) {
                errors.push("Status must be Admitted or Discharged.");
            }
            if (status === "Admitted" && dischargeDate) {
                errors.push("Discharge date must be empty when status is Admitted.");
            }
            if (status === "Discharged") {
                if (!dischargeDate) {
                    errors.push("Discharge date is required when status is Discharged.");
                } else if (admitDate && dischargeDate < admitDate) {
                    errors.push("Discharge date must be on or after the admission date.");
                }
            }

            renderFormErrors(admFormClientError, errors, event);
        });
    }

    // 13. Inline admission status & discharge date controls
    const inlineAdmissionError = document.getElementById("admissions-inline-error");
    document.querySelectorAll(".inline-admission-form").forEach((form) => {
        const statusSel = form.querySelector(".inline-adm-status");
        const dischargeInput = form.querySelector(".inline-discharge-date");
        const admitDate = form.dataset.admitDate || "";

        if (!statusSel || !dischargeInput) return;

        function syncInlineRowState() {
            if (statusSel.value === "Discharged") {
                dischargeInput.disabled = false;
                dischargeInput.required = true;
                if (admitDate) {
                    dischargeInput.min = admitDate;
                }
            } else {
                dischargeInput.value = "";
                dischargeInput.disabled = true;
                dischargeInput.required = false;
            }
        }

        syncInlineRowState();
        statusSel.addEventListener("change", () => {
            syncInlineRowState();
            if (inlineAdmissionError) {
                inlineAdmissionError.hidden = true;
            }
        });

        form.addEventListener("submit", (event) => {
            const errors = [];
            const status = statusSel.value;
            const dischargeDate = dischargeInput.value.trim();

            if (status === "Admitted") {
                dischargeInput.value = "";
            } else if (status === "Discharged") {
                if (!dischargeDate) {
                    errors.push(
                        "Discharge date is required when updating status to Discharged."
                    );
                } else if (admitDate && dischargeDate < admitDate) {
                    errors.push(
                        `Discharge date must be on or after the admission date (${admitDate}).`
                    );
                }
            }

            if (inlineAdmissionError) {
                renderFormErrors(inlineAdmissionError, errors, event);
            } else if (errors.length > 0) {
                event.preventDefault();
            }
        });
    });

    // 14. Instant live search + client-side validation for Departments page
    setupLiveSearchFilter({
        inputId: "department-search",
        rowSelector: ".department-row",
        countId: "department-visible-count",
        emptyRowId: "no-department-filter-results",
        label: "departments",
    });

    const departmentForm = document.getElementById("department-form");
    const deptFormClientError = document.getElementById("department-form-client-error");

    if (departmentForm && deptFormClientError) {
        departmentForm.addEventListener("submit", (event) => {
            const deptName = (document.getElementById("dept_name")?.value || "").trim();
            const location = (document.getElementById("location")?.value || "").trim();
            const errors = [];

            if (!deptName) {
                errors.push("Department name is required.");
            } else if (deptName.length > 100) {
                errors.push("Department name must be 100 characters or fewer.");
            }

            if (!location) {
                errors.push("Location is required.");
            } else if (location.length > 100) {
                errors.push("Location must be 100 characters or fewer.");
            }

            renderFormErrors(deptFormClientError, errors, event);
        });
    }
});
