(() => {
    "use strict";

    const form = document.getElementById("travel-form");
    const generateBtn = document.getElementById("generate-btn");
    const btnLabel = generateBtn.querySelector(".btn-label");
    const spinner = generateBtn.querySelector(".spinner");
    const formError = document.getElementById("form-error");

    const resumeInput = document.getElementById("resume-thread-id");
    const resumeBtn = document.getElementById("resume-btn");
    const resumeError = document.getElementById("resume-error");

    const emptyState = document.getElementById("empty-state");
    const loadingState = document.getElementById("loading-state");
    const resultsContainer = document.getElementById("results-container");
    const modeBadge = document.getElementById("mode-badge");
    const currentThreadEl = document.getElementById("current-thread-id");
    const warningsBox = document.getElementById("warnings-box");
    const errorsBox = document.getElementById("errors-box");

    const modifyBtn = document.getElementById("modify-btn");
    const regenerateBtn = document.getElementById("regenerate-btn");
    const pdfBtn = document.getElementById("pdf-btn");

    let isSubmitting = false;
    let activeThreadId = null;

    function escapeHtml(value) {
        if (value === null || value === undefined) return "";
        return String(value)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function setDefaultDates() {
        const startEl = document.getElementById("start_date");
        const endEl = document.getElementById("end_date");
        const today = new Date();
        const start = new Date(today);
        start.setDate(today.getDate() + 7);
        const end = new Date(start);
        end.setDate(start.getDate() + 3);

        if (!startEl.value) startEl.value = start.toISOString().split("T")[0];
        if (!endEl.value) endEl.value = end.toISOString().split("T")[0];
    }

    async function checkHealth() {
        const pill = document.getElementById("health-status");
        const text = document.getElementById("health-text");
        try {
            const resp = await fetch("/health");
            if (!resp.ok) throw new Error("Health check failed");
            const data = await resp.json();
            pill.classList.add("online");
            pill.classList.remove("offline");
            text.textContent = `Online • DB: ${data.database || "ok"}`;
        } catch {
            pill.classList.add("offline");
            pill.classList.remove("online");
            text.textContent = "Backend Offline";
        }
    }

    function getSelectedInterests() {
        return Array.from(document.querySelectorAll("#interest-chips .chip.active"))
            .map((chip) => chip.dataset.value);
    }

    function setLoading(loading) {
        isSubmitting = loading;
        generateBtn.disabled = loading;
        regenerateBtn.disabled = loading;
        btnLabel.textContent = loading ? "Generating Travel Plan..." : "Generate Travel Plan";
        spinner.classList.toggle("hidden", !loading);
        if (loadingState) {
            loadingState.classList.toggle("hidden", !loading);
        }
        if (loading) {
            emptyState.classList.add("hidden");
            resultsContainer.classList.add("hidden");
        }
    }

    function showError(el, message) {
        el.textContent = message;
        el.classList.remove("hidden");
    }

    function clearError(el) {
        el.textContent = "";
        el.classList.add("hidden");
    }

    function validatePayload(payload) {
        if (!payload.origin || payload.origin.length < 2) {
            return "Please enter a valid departure city or IATA code.";
        }
        if (!payload.destination || payload.destination.length < 2) {
            return "Please enter a valid destination.";
        }
        if (!payload.start_date || !payload.end_date) {
            return "Please select both departure and return dates.";
        }
        if (payload.end_date < payload.start_date) {
            return "Return date must be on or after the departure date.";
        }
        if (!payload.budget || payload.budget <= 0) {
            return "Budget must be greater than 0.";
        }
        return null;
    }

    function renderPlan(data) {
        activeThreadId = data.thread_id;
        if (loadingState) loadingState.classList.add("hidden");
        emptyState.classList.add("hidden");
        resultsContainer.classList.remove("hidden");

        currentThreadEl.textContent = data.thread_id;
        modeBadge.textContent = data.mode.replace("_", " ");
        modeBadge.className = "badge " + (data.mode === "live" ? "badge-success" : "badge-warning");

        if (data.warnings && data.warnings.length > 0) {
            warningsBox.innerHTML = data.warnings.map((w) => `<div>• ${escapeHtml(w)}</div>`).join("");
            warningsBox.classList.remove("hidden");
        } else {
            warningsBox.classList.add("hidden");
        }

        if (data.errors && data.errors.length > 0) {
            errorsBox.innerHTML = data.errors.map((e) => `<div>• ${escapeHtml(e)}</div>`).join("");
            errorsBox.classList.remove("hidden");
        } else {
            errorsBox.classList.add("hidden");
        }

        document.getElementById("plan-title").textContent = `Trip Overview: ${data.destination}`;
        document.getElementById("plan-summary").textContent = data.summary || "No summary available.";

        const kpiEl = document.getElementById("trip-kpi-strip");
        if (kpiEl) {
            const bInfo = data.budget_breakdown || {};
            const routeText = data.origin ? `${escapeHtml(data.origin)} → ${escapeHtml(data.destination)}` : escapeHtml(data.destination);
            const datesText = data.start_date
                ? `${escapeHtml(data.start_date)}${data.end_date ? ` – ${escapeHtml(data.end_date)}` : ""}`
                : "Not specified";
            const budgetText = bInfo.user_budget != null
                ? `${bInfo.user_budget} ${escapeHtml(bInfo.currency || "USD")}`
                : "Not specified";
            kpiEl.innerHTML = `
                <div class="kpi-card"><div class="kpi-label">Route</div><div class="kpi-val">${routeText}</div></div>
                <div class="kpi-card"><div class="kpi-label">Travel Dates</div><div class="kpi-val">${datesText}</div></div>
                <div class="kpi-card"><div class="kpi-label">Travellers</div><div class="kpi-val">${data.travelers || 1} guest(s)</div></div>
                <div class="kpi-card"><div class="kpi-label">Target Budget</div><div class="kpi-val">${budgetText}</div></div>
            `;
        }

        // Flights: separate Live API flights from Test/Demo flight offers
        const flightsEl = document.getElementById("flights-list");
        const ext = data.external_links || {};
        const dateRangeText = data.start_date ? `${escapeHtml(data.start_date)}${data.end_date ? ` to ${escapeHtml(data.end_date)}` : ""}` : "";
        const externalFlightHtml = ext.flights_search_url
            ? `<div class="external-search-box">
                    <div class="external-search-meta">
                        <span class="badge badge-cyan">External Live Search (Not API-Verified)</span>
                        ${dateRangeText ? `<span>${escapeHtml(data.origin || "")} → ${escapeHtml(data.destination)} (${dateRangeText})</span>` : ""}
                    </div>
                    <a href="${escapeHtml(ext.flights_search_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-secondary btn-sm">Search Live Flights (Google Flights)</a>
               </div>`
            : "";

        const futureNoticeHtml = `<div class="alert alert-warning">Live future flight schedules and bookable fares are not available through the currently configured free/test API access. Access to these services may require a paid provider plan or approval. You can still search current fares through Google Flights.</div>`;

        if (!data.flights || data.flights.length === 0) {
            flightsEl.innerHTML = futureNoticeHtml + externalFlightHtml + `<p class="sub-card-meta">No live API flight offers available.</p>`;
        } else {
            const renderFlightCard = (f) => {
                const label = f.status_label || (f.is_estimate ? "Demo data" : "Live API data");
                const badgeClass = f.data_origin === "live_api" ? "badge-success" : "badge-warning";
                const metaParts = [];
                if (f.duration) metaParts.push(`Duration: ${escapeHtml(f.duration)}`);
                if (f.stops != null) metaParts.push(f.stops === 0 ? "Direct" : `${f.stops} stop(s)`);
                if (f.cabin_class) metaParts.push(escapeHtml(f.cabin_class));
                const priceTag = f.data_origin === "test_data"
                    ? " (Simulated Test Price)"
                    : (f.verification_status === "price_revalidated" ? " (Revalidated)" : " (Search offer)");
                const priceHtml = f.total_price != null
                    ? `<div class="hotel-price">${f.total_price} ${escapeHtml(f.currency || "")}${priceTag}</div>`
                    : "";
                const bagHtml = f.baggage_allowance ? `<div class="sub-card-meta">Baggage: ${escapeHtml(f.baggage_allowance)}</div>` : "";
                const provHtml = f.provider ? `<div class="sub-card-meta">Provider: ${escapeHtml(f.provider)}${f.retrieved_at ? ` • Retrieved: ${escapeHtml(f.retrieved_at.slice(0, 19))}Z` : ""}</div>` : "";
                return `
                <div class="sub-card">
                    <div class="sub-card-top">
                        <span class="sub-card-title">${escapeHtml(f.airline)} ${f.flight_number ? `(${escapeHtml(f.flight_number)})` : ""}</span>
                        <span class="badge ${badgeClass}">${escapeHtml(label)}</span>
                    </div>
                    <div class="sub-card-meta">${escapeHtml(f.departure_airport || "-")} → ${escapeHtml(f.arrival_airport || "-")}</div>
                    <div class="sub-card-meta">Dep: ${escapeHtml(f.departure_time || "N/A")} | Arr: ${escapeHtml(f.arrival_time || "N/A")}</div>
                    ${metaParts.length ? `<div class="sub-card-meta">${metaParts.join(" • ")}</div>` : ""}
                    ${priceHtml}
                    ${bagHtml}
                    ${provHtml}
                    ${f.note ? `<div class="sub-card-meta">${escapeHtml(f.note)}</div>` : ""}
                </div>
            `;
            };

            const liveFlights = data.flights.filter((f) => f.data_origin === "live_api");
            const testOrDemoFlights = data.flights.filter((f) => f.data_origin !== "live_api");

            let flightHtml = "";
            if (liveFlights.length > 0) {
                flightHtml += `<div class="hotel-group-title">Live Flight Offers &amp; Schedules</div>` + liveFlights.map(renderFlightCard).join("");
            } else {
                flightHtml += futureNoticeHtml + `<div class="hotel-group-title">Live Flight Offers</div><p class="sub-card-meta">No live bookable flight offers available.</p>`;
            }
            if (testOrDemoFlights.length > 0) {
                flightHtml += `<div class="hotel-group-title">Development / Test &amp; Demo Flight Offers (Not Real Inventory)</div>` + testOrDemoFlights.map(renderFlightCard).join("");
            }
            flightsEl.innerHTML = externalFlightHtml + flightHtml;
        }

        // Hotels: separate Verified Hotel Information vs Unverified Search Leads
        const hotelsEl = document.getElementById("hotels-list");
        const externalHotelHtml = ext.hotels_search_url
            ? `<div class="external-search-box">
                    <div class="external-search-meta">
                        <span class="badge badge-cyan">External Live Search (Not API-Verified)</span>
                        <span>${escapeHtml(data.destination)}${dateRangeText ? ` • ${dateRangeText}` : ""} • ${data.travelers || 1} guest(s)</span>
                    </div>
                    <a href="${escapeHtml(ext.hotels_search_url)}" target="_blank" rel="noopener noreferrer" class="btn btn-secondary btn-sm">Search Hotels &amp; Check Availability</a>
               </div>`
            : "";

        if (!data.hotels || data.hotels.length === 0) {
            hotelsEl.innerHTML = externalHotelHtml + `<p class="sub-card-meta">No specific hotel properties could be identified. Live availability and pricing are unavailable.</p>`;
        } else {
            const renderHotelCard = (h) => {
                const isVerified = h.verification_status === "Source verified" || h.verification_status === "Booking availability verified";
                const statusBadge = isVerified
                    ? `<span class="badge badge-success">${escapeHtml(h.verification_status)}</span>`
                    : `<span class="badge badge-warning">Unverified search result</span>`;

                const currencyLabel = h.currency || data.budget_breakdown.currency || "";
                const ratings = [
                    h.star_rating ? `<span class="badge badge-cyan">${escapeHtml(h.star_rating)}</span>` : "",
                    h.guest_rating ? `<span class="badge badge-blue">Guest: ${escapeHtml(h.guest_rating)}</span>` : "",
                ].filter(Boolean).join(" ");

                const priceHtml = h.total_stay_price != null
                    ? `<div class="hotel-price">Total: ${h.total_stay_price} ${escapeHtml(currencyLabel)}${h.estimated_price_per_night != null ? ` (~${h.estimated_price_per_night}/night)` : ""} ${h.price_verified ? "(Verified)" : "(Estimated)"}</div>`
                    : (h.estimated_price_per_night != null
                        ? `<div class="hotel-price">${h.estimated_price_per_night} ${escapeHtml(currencyLabel)} / night ${h.price_verified ? "(Verified)" : "(Estimated)"}</div>`
                        : "");

                const roomHtml = h.room_type ? `<div class="sub-card-meta">Room: ${escapeHtml(h.room_type)}${h.meal_plan ? ` • ${escapeHtml(h.meal_plan)}` : ""}</div>` : "";
                const cancelHtml = h.cancellation_policy ? `<div class="sub-card-meta">Cancellation: ${escapeHtml(h.cancellation_policy)}</div>` : "";
                const provHtml = h.provider ? `<div class="sub-card-meta">Provider: ${escapeHtml(h.provider)}</div>` : "";

                const locationHtml = h.location
                    ? `<div class="sub-card-meta">Location: ${escapeHtml(h.location)}</div>`
                    : "";

                const summaryHtml = h.summary
                    ? `<p class="hotel-desc">${escapeHtml(h.summary)}</p>`
                    : "";

                const sourceHtml = h.source_url
                    ? `<a href="${escapeHtml(h.source_url)}" target="_blank" rel="noopener noreferrer" class="hotel-link">View External Property Page${h.source_name ? ` (${escapeHtml(h.source_name)})` : ""}</a>`
                    : "";

                return `
                <div class="sub-card hotel-card">
                    <div class="sub-card-top">
                        <span class="sub-card-title">${escapeHtml(h.name)}</span>
                        ${statusBadge}
                    </div>
                    ${ratings ? `<div class="hotel-ratings">${ratings}</div>` : ""}
                    ${locationHtml}
                    ${roomHtml}
                    ${priceHtml}
                    ${cancelHtml}
                    ${summaryHtml}
                    ${provHtml}
                    <div class="hotel-availability">${escapeHtml(h.availability_note || "General hotel research — availability not verified.")}</div>
                    ${sourceHtml}
                </div>`;
            };

            const verified = data.hotels.filter(
                (h) => h.verification_status === "Source verified" || h.verification_status === "Booking availability verified"
            );
            const unverified = data.hotels.filter(
                (h) => h.verification_status !== "Source verified" && h.verification_status !== "Booking availability verified"
            );

            let html = `<div class="hotel-group-title">Verified Hotels</div>`;
            if (verified.length > 0) {
                html += verified.map(renderHotelCard).join("");
            } else {
                html += `<p class="sub-card-meta">No hotels could be independently verified for this search.</p>`;
            }
            if (unverified.length > 0) {
                html += `<div class="hotel-group-title">Unverified Hotel Suggestions</div>` + unverified.map(renderHotelCard).join("");
            }
            hotelsEl.innerHTML = externalHotelHtml + html;
        }

        // Itinerary (collapsible day timeline)
        const itineraryEl = document.getElementById("itinerary-list");
        const toggleDaysBtn = document.getElementById("toggle-days-btn");
        if (!data.itinerary || data.itinerary.length === 0) {
            itineraryEl.innerHTML = `<p class="sub-card-meta">No itinerary generated.</p>`;
            if (toggleDaysBtn) toggleDaysBtn.classList.add("hidden");
        } else {
            if (toggleDaysBtn) {
                toggleDaysBtn.classList.remove("hidden");
                toggleDaysBtn.textContent = "Collapse All";
            }
            itineraryEl.innerHTML = data.itinerary.map((day) => `
                <details class="day-card" open>
                    <summary class="day-header">
                        <strong>Day ${day.day}: ${escapeHtml(day.theme)}</strong>
                        <span class="sub-card-meta">${escapeHtml(day.date || "")}</span>
                    </summary>
                    ${(day.activities || []).map((act) => `
                        <div class="activity-row">
                            <span class="activity-time">${escapeHtml(act.time)}</span>
                            <div>
                                <div><strong>${escapeHtml(act.title)}</strong></div>
                                <div class="sub-card-meta">${escapeHtml(act.description)}</div>
                            </div>
                            <span class="sub-card-meta">${act.estimated_cost != null ? `${act.estimated_cost} ${escapeHtml(data.budget_breakdown.currency)}` : ""}</span>
                        </div>
                    `).join("")}
                </details>
            `).join("");
        }

        // Budget
        const b = data.budget_breakdown;
        const statusBadge = document.getElementById("budget-status-badge");
        if (b.within_budget === true) {
            statusBadge.textContent = "Within Target Budget";
            statusBadge.className = "badge badge-success";
        } else if (b.within_budget === false) {
            statusBadge.textContent = "Exceeds Target Budget";
            statusBadge.className = "badge badge-warning";
        } else {
            statusBadge.textContent = "Pricing Incomplete";
            statusBadge.className = "badge badge-muted";
        }

        const cur = escapeHtml(b.currency || "USD");
        const fmt = (val) => (val != null ? `${val} ${cur}` : `<span class="sub-card-meta">Not available</span>`);
        document.getElementById("budget-grid").innerHTML = `
            <div class="budget-item"><div class="budget-label">Your Target Budget</div><div class="budget-value">${fmt(b.user_budget)}</div></div>
            <div class="budget-item"><div class="budget-label">Accommodation (Verified)</div><div class="budget-value">${fmt(b.accommodation)}</div></div>
            <div class="budget-item"><div class="budget-label">Flights &amp; Transport</div><div class="budget-value">${fmt(b.transport)}</div></div>
            <div class="budget-item"><div class="budget-label">Food &amp; Dining</div><div class="budget-value">${fmt(b.food)}</div></div>
            <div class="budget-item"><div class="budget-label">Activities</div><div class="budget-value">${fmt(b.activities)}</div></div>
            <div class="budget-item total"><div class="budget-label">Total Sourced Costs</div><div class="budget-value">${fmt(b.total_estimated)}</div></div>
        ` + (b.note ? `<p class="sub-card-meta" style="grid-column: 1 / -1; margin-top: 0.25rem;">${escapeHtml(b.note)}</p>` : "");
    }

    async function submitPlan(useExistingThread = false) {
        if (isSubmitting) return;
        clearError(formError);

        const originIata = document.getElementById("origin_iata").value.trim();
        const destIata = document.getElementById("destination_iata").value.trim();

        const payload = {
            origin: document.getElementById("origin").value.trim(),
            origin_iata: originIata || null,
            destination: document.getElementById("destination").value.trim(),
            destination_iata: destIata || null,
            start_date: document.getElementById("start_date").value,
            end_date: document.getElementById("end_date").value,
            travelers: parseInt(document.getElementById("travelers").value, 10) || 1,
            trip_type: document.getElementById("trip_type").value || "round_trip",
            cabin_class: document.getElementById("cabin_class").value || "economy",
            budget: parseFloat(document.getElementById("budget").value),
            currency: document.getElementById("currency").value || null,
            interests: getSelectedInterests(),
            notes: document.getElementById("notes").value.trim() || null,
            thread_id: useExistingThread ? activeThreadId : null,
        };

        const validationMsg = validatePayload(payload);
        if (validationMsg) {
            showError(formError, validationMsg);
            return;
        }

        setLoading(true);
        try {
            const resp = await fetch("/api/plan", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            });
            const data = await resp.json();
            if (!resp.ok) {
                const detail = Array.isArray(data.detail)
                    ? data.detail.map((d) => d.msg).join("; ")
                    : (data.detail || "Failed to generate travel plan.");
                throw new Error(detail);
            }
            renderPlan(data);
        } catch (err) {
            if (loadingState) loadingState.classList.add("hidden");
            if (!activeThreadId) {
                emptyState.classList.remove("hidden");
            } else {
                resultsContainer.classList.remove("hidden");
            }
            showError(formError, err.message || "Unexpected error while generating plan.");
        } finally {
            setLoading(false);
        }
    }

    // Event Listeners
    document.querySelectorAll("#interest-chips .chip").forEach((chip) => {
        chip.addEventListener("click", () => chip.classList.toggle("active"));
    });

    form.addEventListener("submit", (e) => {
        e.preventDefault();
        submitPlan(false);
    });

    regenerateBtn.addEventListener("click", () => {
        submitPlan(true);
    });

    modifyBtn.addEventListener("click", () => {
        document.getElementById("planner-section").scrollIntoView({ behavior: "smooth" });
        document.getElementById("origin").focus();
    });

    pdfBtn.addEventListener("click", () => {
        window.print();
    });

    const toggleDaysBtnEl = document.getElementById("toggle-days-btn");
    if (toggleDaysBtnEl) {
        toggleDaysBtnEl.addEventListener("click", () => {
            const cards = document.querySelectorAll("#itinerary-list details.day-card");
            const anyOpen = Array.from(cards).some((c) => c.open);
            cards.forEach((c) => { c.open = !anyOpen; });
            toggleDaysBtnEl.textContent = anyOpen ? "Expand All" : "Collapse All";
        });
    }

    document.querySelectorAll("#results-tabs .tab-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
            const target = btn.dataset.tab || "all";
            document.querySelectorAll("#results-tabs .tab-btn").forEach((b) => {
                const active = b === btn;
                b.classList.toggle("active", active);
                b.setAttribute("aria-selected", active ? "true" : "false");
            });

            const grid = document.getElementById("flights-hotels-grid");
            document.querySelectorAll("#results-container [data-section]").forEach((sec) => {
                const match = target === "all" || sec.dataset.section === target;
                sec.classList.toggle("tab-hidden", !match);
            });
            if (grid) {
                const showGrid = target === "all" || target === "flights" || target === "hotels";
                grid.classList.toggle("tab-hidden", !showGrid);
                grid.style.gridTemplateColumns = (target === "flights" || target === "hotels") ? "1fr" : "";
            }
        });
    });

    resumeBtn.addEventListener("click", async () => {
        clearError(resumeError);
        const threadId = resumeInput.value.trim();
        if (!threadId) {
            showError(resumeError, "Please enter a Thread ID.");
            return;
        }
        resumeBtn.disabled = true;
        try {
            const resp = await fetch(`/api/plan/${encodeURIComponent(threadId)}`);
            const data = await resp.json();
            if (!resp.ok) {
                throw new Error(data.detail || "Session not found.");
            }
            renderPlan(data);
        } catch (err) {
            showError(resumeError, err.message || "Failed to load session.");
        } finally {
            resumeBtn.disabled = false;
        }
    });

    function setupAutocomplete(inputId, hiddenIataId, dropdownId) {
        const input = document.getElementById(inputId);
        const hiddenIata = document.getElementById(hiddenIataId);
        const dropdown = document.getElementById(dropdownId);
        if (!input || !hiddenIata || !dropdown) return;

        let currentItems = [];
        let activeIndex = -1;

        function closeDropdown() {
            dropdown.classList.add("hidden");
            dropdown.innerHTML = "";
            currentItems = [];
            activeIndex = -1;
        }

        function selectItem(item) {
            input.value = `${item.city} (${item.iata})`;
            hiddenIata.value = item.iata;
            closeDropdown();
        }

        function renderDropdown(items) {
            currentItems = items;
            activeIndex = -1;
            if (!items || items.length === 0) {
                dropdown.innerHTML = `<div class="autocomplete-empty">No supported airport found for flight search.</div>`;
                dropdown.classList.remove("hidden");
                return;
            }
            dropdown.innerHTML = items.map((item, idx) => `
                <div class="autocomplete-item" role="option" data-index="${idx}">
                    <div>
                        <div class="autocomplete-city">${escapeHtml(item.city)}, ${escapeHtml(item.country)}</div>
                        <div class="autocomplete-airport">${escapeHtml(item.airport)}</div>
                    </div>
                    <span class="autocomplete-iata">${escapeHtml(item.iata)}</span>
                </div>
            `).join("");
            dropdown.classList.remove("hidden");

            dropdown.querySelectorAll(".autocomplete-item").forEach((el) => {
                el.addEventListener("mousedown", (e) => {
                    e.preventDefault();
                    const idx = parseInt(el.dataset.index, 10);
                    if (currentItems[idx]) selectItem(currentItems[idx]);
                });
            });
        }

        input.addEventListener("input", async () => {
            hiddenIata.value = "";
            const q = input.value.trim();
            if (!q) {
                closeDropdown();
                return;
            }
            try {
                const resp = await fetch(`/api/airports?q=${encodeURIComponent(q)}`);
                if (!resp.ok) throw new Error("Autocomplete request failed");
                const data = await resp.json();
                renderDropdown(data.results || []);
            } catch {
                closeDropdown();
            }
        });

        input.addEventListener("keydown", (e) => {
            if (dropdown.classList.contains("hidden") || currentItems.length === 0) {
                if (e.key === "Escape") closeDropdown();
                return;
            }
            const itemsEls = dropdown.querySelectorAll(".autocomplete-item");
            if (e.key === "ArrowDown") {
                e.preventDefault();
                activeIndex = (activeIndex + 1) % currentItems.length;
                itemsEls.forEach((el, i) => el.classList.toggle("active", i === activeIndex));
            } else if (e.key === "ArrowUp") {
                e.preventDefault();
                activeIndex = (activeIndex - 1 + currentItems.length) % currentItems.length;
                itemsEls.forEach((el, i) => el.classList.toggle("active", i === activeIndex));
            } else if (e.key === "Enter" && activeIndex >= 0) {
                e.preventDefault();
                selectItem(currentItems[activeIndex]);
            } else if (e.key === "Escape") {
                closeDropdown();
            }
        });

        document.addEventListener("click", (e) => {
            if (!input.contains(e.target) && !dropdown.contains(e.target)) {
                closeDropdown();
            }
        });
    }

    setupAutocomplete("origin", "origin_iata", "origin-dropdown");
    setupAutocomplete("destination", "destination_iata", "destination-dropdown");

    setDefaultDates();
    checkHealth();
})();
