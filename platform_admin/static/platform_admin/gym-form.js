(() => {
  "use strict";
  const form = document.getElementById("gym-form");
  if (!form) return;
  const gender = document.getElementById("id_gender");
  const staffEnabled = document.getElementById("id_staff_editor_enabled");
  if (staffEnabled) {
    const controls = [...form.querySelectorAll('[name^="staff_"]')].filter(el => !['staff_editor_present','staff_editor_enabled'].includes(el.name));
    const syncStaff = () => controls.forEach(el => { el.disabled = !staffEnabled.checked; });
    staffEnabled.addEventListener("change", syncStaff);
    syncStaff();
  }
  const persianNumber = n => Number(n).toLocaleString("fa-IR");

  function normalizedText(text) {
    return String(text || "")
      .replace(/[يى]/g, "ی").replace(/ك/g, "ک")
      .replace(/[\u064b-\u065f]/g, "").trim().toLowerCase();
  }
  function asciiNumbers(text) {
    return String(text || "").replace(/[۰-۹]/g, c => String("۰۱۲۳۴۵۶۷۸۹".indexOf(c)))
      .replace(/[٠-٩]/g, c => String("٠١٢٣٤٥٦٧٨٩".indexOf(c))).replace(/،/g, ",");
  }

  // Local parsing only — no URL request or external geocoding occurs.
  function parseLatLng(text) {
    let source = asciiNumbers(text).trim();
    if (!source) return null;
    try { source = decodeURIComponent(source); } catch (_) { /* malformed URL */ }
    const patterns = [
      /^(-?\d{1,2}(?:\.\d+)?)\s*[,\s]\s*(-?\d{1,3}(?:\.\d+)?)$/,
      /@(-?\d{1,2}(?:\.\d+)?),\s*(-?\d{1,3}(?:\.\d+)?)/,
      /!3d(-?\d+\.\d+)!4d(-?\d+\.\d+)/,
      /[?&](?:q|query|ll|center|destination)=(-?\d{1,2}(?:\.\d+)?)[,\s]+(-?\d{1,3}(?:\.\d+)?)/i,
      /(?:lat|latitude)=(-?\d+\.\d+).{0,80}?(?:lng|lon|longitude)=(-?\d+\.\d+)/i,
      /(?:lng|lon|longitude)=(-?\d+\.\d+).{0,80}?(?:lat|latitude)=(-?\d+\.\d+)/i,
      /(-?\d{2}\.\d{3,}),\s*(-?\d{2}\.\d{3,})/,
    ];
    for (let i = 0; i < patterns.length; i++) {
      const match = source.match(patterns[i]);
      if (!match) continue;
      const lat = Number(match[i === 5 ? 2 : 1]);
      const lng = Number(match[i === 5 ? 1 : 2]);
      if (Number.isFinite(lat) && Number.isFinite(lng) && Math.abs(lat) <= 90 && Math.abs(lng) <= 180) return [lat, lng];
    }
    return null;
  }
  const locationInput = document.getElementById("id_location_input");
  const lat = document.getElementById("id_latitude");
  const lng = document.getElementById("id_longitude");
  const locationStatus = document.getElementById("loc-status");
  if (locationInput && lat && lng && locationStatus) {
    function applyLocation() {
      const coords = parseLatLng(locationInput.value);
      locationStatus.className = "gym-location-status";
      if (coords) {
        lat.value = coords[0];
        lng.value = coords[1];
        locationStatus.classList.add("ok");
        locationStatus.textContent = "مختصات معتبر استخراج شد.";
      } else if (locationInput.value.trim()) {
        locationStatus.classList.add("err");
        locationStatus.textContent = "مختصات در لینک پیدا نشد؛ لینک کامل یا مختصات مستقیم وارد کنید.";
      } else {
        locationStatus.textContent = "می‌توانید عرض و طول جغرافیایی را مستقیماً وارد کنید.";
      }
    }
    locationInput.addEventListener("change", applyLocation);
    locationInput.addEventListener("paste", () => setTimeout(applyLocation, 0));
    // Do not change manually entered values while editing a valid stored form.
    if (!locationInput.value.trim() && (lat.value || lng.value)) locationStatus.textContent = "مختصات به‌صورت مستقیم وارد شده است.";
  }

  // Accessible error and help associations. BoundField errors stay next to the input.
  function setupField(wrapper) {
    if (!wrapper || wrapper.dataset.gymReady) return;
    wrapper.dataset.gymReady = "1";
    const field = wrapper.querySelector("input:not([type=hidden]),textarea,select");
    if (field) {
      const desc = [];
      const help = wrapper.querySelector(".gym-hint[id]");
      const errors = wrapper.querySelector(".gym-errors[id]");
      if (help) desc.push(help.id);
      if (errors) {
        desc.push(errors.id);
        field.setAttribute("aria-invalid", "true");
      }
      const prior = (field.getAttribute("aria-describedby") || "").split(/\s+/).filter(Boolean);
      if (desc.length || prior.length) field.setAttribute("aria-describedby", [...new Set([...prior, ...desc])].join(" "));
    }
    const file = wrapper.querySelector("input[type=file]");
    if (file) setupFile(file, wrapper);
  }
  function setupFile(input, wrapper) {
    if (input.dataset.previewReady) return;
    input.dataset.previewReady = "1";
    const preview = wrapper.querySelector("[data-file-preview]");
    const notice = wrapper.querySelector("[data-file-notice]");
    let urls = [];
    function resetUrls() {
      urls.forEach(url => URL.revokeObjectURL(url));
      urls = [];
      if (preview) preview.replaceChildren();
    }
    input.addEventListener("change", () => {
      resetUrls();
      const rejected = [];
      Array.from(input.files || []).forEach(file => {
        const accepted = /\.(png|webp)$/i.test(file.name) || ["image/png", "image/webp", "image/x-png"].includes(file.type);
        if (!accepted) {
          rejected.push(file.name + ": فقط PNG یا WebP");
          return;
        }
        if (file.size > 600 * 1024) {
          rejected.push(file.name + ": بیش از ۶۰۰ کیلوبایت");
          return;
        }
        if (preview) {
          const image = document.createElement("img");
          const url = URL.createObjectURL(file);
          urls.push(url);
          image.src = url;
          image.alt = "پیش‌نمایش " + file.name;
          preview.append(image);
        }
      });
      const problem = rejected.join("؛ ");
      input.setCustomValidity(problem);
      if (notice) notice.textContent = problem;
      // Avoid asking Django to clear and replace the same file at once.
      if (input.files && input.files.length && !problem) {
        const clear = wrapper.querySelector('input[type="checkbox"][name$="-clear"]');
        if (clear) clear.checked = false;
      }
    });
    window.addEventListener("pagehide", resetUrls, { once: true });
  }
  form.querySelectorAll(".gym-field").forEach(setupField);

  // Selection search is only a visual filter; checked values are never changed.
  form.querySelectorAll("[data-choice-picker]").forEach(box => {
    const input = box.querySelector("[data-choice-search]");
    const count = box.querySelector("[data-choice-count]");
    const empty = box.querySelector("[data-choice-empty]");
    const options = [...box.querySelectorAll("[data-choice-item]")];
    function refresh() {
      const query = normalizedText(input.value);
      let visible = 0, selected = 0;
      options.forEach(option => {
        const match = normalizedText(option.textContent).includes(query);
        option.hidden = !match;
        if (match) visible++;
        if (option.querySelector("input:checked")) selected++;
      });
      if (count) count.textContent = persianNumber(selected) + " انتخاب‌شده";
      if (empty) empty.hidden = visible !== 0 || !query;
    }
    input.addEventListener("input", refresh);
    box.addEventListener("change", refresh);
    refresh();
  });

  // Keep the main form's own values for the active gender; inactive stored
  // values stay in the DOM but are omitted to allow the server to preserve them.
  function activeDayRate(group, slot) {
    const expected = group === "women" ? "female" : "male";
    return [...form.querySelectorAll('[data-formset][data-prefix="day_rates"] [data-formset-row]')].some(row => {
      if (row.querySelector('input[name$="-DELETE"]')?.checked) return false;
      const groupField = row.querySelector('[name$="-gender"]');
      const slotField = row.querySelector('[name$="-slot"]');
      const start = row.querySelector('[name$="-start_time"]');
      const end = row.querySelector('[name$="-end_time"]');
      return groupField?.value === expected && slotField?.value === String(slot) && Boolean(start?.value || end?.value);
    });
  }
  function updateTariffs() {
    if (!gender) return;
    form.querySelectorAll("[data-tariff]").forEach(card => {
      const active = gender.value === "both" || gender.value === card.dataset.tariff;
      card.hidden = !active;
      card.disabled = !active; // Includes structured-days hidden marker.
      // An invalid POST can have individually disabled server-rendered fields.
      // Reactivating the group must enable them again, not just the fieldset.
      card.querySelectorAll("input,select,textarea").forEach(control => { control.disabled = !active; });
      card.querySelectorAll("[data-tariff-row]").forEach(row => {
        const slot = Number(row.dataset.slot);
        const price = row.querySelector('input[type="number"]');
        const times = [...row.querySelectorAll('input[type="time"]')];
        if (!price || times.length !== 2) return;
        const hasTime = times.some(input => Boolean(input.value));
        const hasPrice = price.value !== "";
        const dayRate = slot !== 0 && activeDayRate(card.dataset.tariff, slot);
        // A price-only slot is valid when a day-specific interval uses it.
        const requiresTime = active && (slot === 0 || hasTime || (hasPrice && !dayRate));
        price.required = active && (slot === 0 || hasTime || dayRate);
        times.forEach(input => { input.required = requiresTime; });
        row.querySelectorAll("input[required]").forEach(input => input.setAttribute("aria-required","true"));
        row.querySelectorAll("input:not([required])").forEach(input => input.removeAttribute("aria-required"));
      });
    });
    form.querySelectorAll("[data-gender-jump]").forEach(link => {
      link.hidden = gender.value !== "both" && gender.value !== link.dataset.genderJump;
    });
    // Historical per-day records remain visible when their group is disabled.
    // Keep hidden primary keys/management fields submitted, and lock the
    // displayed controls without dropping values from the DOM.
    form.querySelectorAll('[data-formset][data-prefix="day_hours"] [data-formset-row], [data-formset][data-prefix="day_rates"] [data-formset-row]').forEach(row => {
      const identifier = row.querySelector('input[type=hidden][name$="-id"]');
      const group = row.querySelector('[name$="-gender"]');
      if (!identifier?.value || !group) return;
      const active = gender.value === "both" || (gender.value === "men" && group.value === "male") || (gender.value === "women" && group.value === "female");
      row.classList.toggle("is-inactive", !active);
      const note = row.querySelector("[data-historical-notice]");
      if (note) note.hidden = active;
      row.querySelectorAll("input:not([type=hidden]), select, textarea").forEach(control => { control.disabled = !active; });
      const deletion = row.querySelector('input[name$="-DELETE"]');
      const fields = row.querySelector("[data-formset-fields]");
      const deleteNotice = row.querySelector("[data-delete-notice]");
      const deleted = active && Boolean(deletion?.checked);
      row.classList.toggle("is-deleted", deleted);
      if (fields) fields.hidden = deleted;
      if (deleteNotice) deleteNotice.hidden = !deleted;
    });
  }
  gender?.addEventListener("change", updateTariffs);
  form.addEventListener("input", event => {
    if (event.target.closest("[data-tariff], [data-formset][data-prefix=day_rates]")) updateTariffs();
  });

  function setupInlineRow(row, container) {
    if (row.dataset.inlineReady) return;
    row.dataset.inlineReady = "1";
    row.querySelectorAll(".gym-field").forEach(setupField);
    const deletion = row.querySelector('input[type=checkbox][name$="-DELETE"]');
    const fields = row.querySelector("[data-formset-fields]");
    const deleteText = row.querySelector("[data-delete-text]");
    const notice = row.querySelector("[data-delete-notice]");
    function updateRow() {
      const deleted = Boolean(deletion?.checked);
      row.classList.toggle("is-deleted", deleted);
      if (fields) fields.hidden = deleted;
      if (notice) notice.hidden = !deleted;
      if (deleteText) deleteText.textContent = deleted ? "بازگرداندن ردیف" : "حذف ردیف";
      // Keep input values and management/DELETE data submitted (the Django
      // formset validates them and handles the explicit delete transaction).
      updateTariffs();
    }
    deletion?.addEventListener("change", updateRow);
    const closed = row.querySelector('input[type="checkbox"][name$="-is_closed"]');
    if (closed) {
      function updateClosed() {
        for (const key of ["open_time","close_time"]) {
          const field = row.querySelector('[data-gym-field="' + key + '"]');
          if (field) field.hidden = closed.checked;
        }
      }
      closed.addEventListener("change", updateClosed);
      updateClosed();
    }
    updateRow();
  }

  form.querySelectorAll("[data-formset]").forEach(container => {
    const prefix = container.dataset.prefix;
    const total = form.elements.namedItem(prefix + "-TOTAL_FORMS");
    const rows = container.querySelector("[data-formset-rows]");
    const template = container.querySelector("[data-formset-template]");
    const add = container.querySelector("[data-formset-add]");
    const message = container.querySelector("[data-formset-message]");
    const max = Number(container.dataset.maxNum);
    if (!total || !rows || !template || !add) return;
    rows.querySelectorAll("[data-formset-row]").forEach(row => setupInlineRow(row,container));

    function refreshAdd() {
      const n = Number(total.value);
      add.disabled = Number.isFinite(max) && max > 0 && n >= max;
      if (message) message.textContent = add.disabled ? "به حداکثر تعداد ردیف رسیده‌اید." : "";
    }
    add.addEventListener("click", () => {
      const i = Number(total.value);
      if (!Number.isInteger(i) || i < 0 || (max > 0 && i >= max)) return;
      const fragment = template.content.cloneNode(true);
      fragment.querySelectorAll("*").forEach(el => {
        for (const attr of Array.from(el.attributes)) {
          if (attr.value.includes("__prefix__")) el.setAttribute(attr.name, attr.value.replaceAll("__prefix__", String(i)));
        }
      });
      const row = fragment.querySelector("[data-formset-row]");
      if (!row) return;
      const rowNumber = row.querySelector("[data-row-number]");
      if (rowNumber) rowNumber.textContent = persianNumber(i + 1);
      rows.append(fragment);
      total.value = String(i + 1);
      setupInlineRow(row,container);
      refreshAdd();
      row.querySelector("select,input:not([type=hidden],[type=checkbox])")?.focus({ preventScroll: true });
    });
    refreshAdd();
  });
  form.addEventListener("change", updateTariffs);
  updateTariffs();

  // Reveal collapsed subsections whenever their server/client errors need attention.
  let revealSection = () => {};
  function reveal(target) {
    if (!target) return;
    let parent = target.closest("details");
    while (parent) {
      parent.open = true;
      parent = parent.parentElement?.closest("details");
    }
  }
  form.querySelectorAll(".has-error,.gym-errors").forEach(reveal);
  let validationCycle = false;
  form.addEventListener("invalid", event => {
    reveal(event.target);
    if (!validationCycle) {
      validationCycle = true;
      revealSection(event.target);
      setTimeout(() => { validationCycle = false; },0);
    } else if (event.target.closest(".gym-section")?.hidden) {
      event.preventDefault();
    }
  }, true);
  document.getElementById("gym-error-summary")?.querySelectorAll('a[href^="#"]').forEach(link => {
    link.addEventListener("click", event => {
      let target = document.getElementById(link.hash.slice(1));
      if (!target) {
        // Legacy compatibility fields have no new-UI control.
        target = document.getElementById("gym-schedule");
      }
      if (!target) return;
      event.preventDefault();
      reveal(target);
      revealSection(target);
      target.scrollIntoView({ block: "center", behavior: "auto" });
      if (!target.disabled && typeof target.focus === "function") target.focus({preventScroll:true});
    });
  });

  // The seven original sections form a single progressive disclosure editor.
  // Never disable fields merely because the section is hidden; FormData and
  // server-side validation continue to operate on the complete gym form.
  const nav = document.querySelector(".gym-section-links");
  const navLinks = nav ? [...nav.querySelectorAll('a[href^="#"]')] : [];
  const sections = navLinks.map(link => document.getElementById(link.hash.slice(1)));
  const progress = document.querySelector("[data-section-progress]");
  const showAll = document.querySelector("[data-show-all]");
  const steps = document.querySelector("[data-step-actions]");
  const prev = document.querySelector("[data-step-back]");
  const next = document.querySelector("[data-step-next]");
  if (!sections.length || sections.some(section => !section)) return;
  let all = false;
  let current = sections.findIndex(section => section.querySelector(".has-error,.gym-errors"));
  const hashTarget = document.getElementById(location.hash.slice(1));
  if (current < 0 && hashTarget) current = sections.findIndex(section => section.contains(hashTarget) || section === hashTarget);
  if (current < 0) current = 0;
  function setSection(index, scroll=false) {
    current=Math.max(0,Math.min(index,sections.length-1));
    sections.forEach((section,i) => {section.hidden=!all && i!==current;});
    navLinks.forEach((link,i) => {
      link.classList.toggle("active", i===current);
      if (i===current) link.setAttribute("aria-current","location");
      else link.removeAttribute("aria-current");
    });
    if (progress) progress.textContent = persianNumber(current+1) + " از " + persianNumber(navLinks.length);
    if (showAll) {
      showAll.setAttribute("aria-pressed",String(all));
      showAll.textContent=all?"نمایش مرحله‌ای":"نمایش همه بخش‌ها";
    }
    if (steps) steps.hidden=all;
    if (prev) prev.disabled=current===0;
    if (next) next.disabled=current===sections.length-1;
    if(scroll) {
      const header=sections[current].querySelector(".gym-section-header h3");
      sections[current].scrollIntoView({block:"start",behavior:"auto"});
      if(header) {header.tabIndex=-1;header.focus({preventScroll:true});}
    }
  }
  revealSection = target => {
    const index=sections.findIndex(section => section===target || section.contains(target));
    if(index>=0) setSection(index,false);
  };
  sections.forEach((section,i) => {
    if(section.querySelector(".has-error,.gym-errors")) navLinks[i].classList.add("has-error");
    navLinks[i].addEventListener("click",event => {
      event.preventDefault();
      setSection(i,true);
    });
  });
  if(showAll) {
    showAll.hidden=false;
    showAll.addEventListener("click",()=>{all=!all;setSection(current,false);});
  }
  prev?.addEventListener("click",()=>setSection(current-1,true));
  next?.addEventListener("click",()=>setSection(current+1,true));
  setSection(current,false);
})();
