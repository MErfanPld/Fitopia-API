(() => {
  "use strict";
  const sidebar = document.getElementById("sidebar");
  const normalize = value => String(value).normalize("NFC").replace(/[يى]/g,"ی").replace(/ك/g,"ک").replace(/[\u200c\s]+/g," ").trim().toLowerCase();
  if (sidebar) {
    const nav = sidebar.querySelector(".workspace-nav");
    const groups = [...nav.querySelectorAll(".nav-group")];
    const direct = [...nav.querySelectorAll(":scope > .nav-link-fp")];
    const search = document.getElementById("menu-search");
    const empty = document.getElementById("menu-empty");
    groups.forEach(group => {
      const current = Boolean(group.querySelector(".nav-link-fp.active"));
      group.classList.toggle("has-current", current);
      group.open = current;
    });
    let searching = false, previous = [];
    search?.addEventListener("input", () => {
      const query = normalize(search.value);
      let count = 0;
      if (query && !searching) {
        previous = groups.map(group => group.open);
        searching = true;
      }
      direct.forEach(link => {
        link.hidden = !normalize(link.textContent).includes(query);
        if (!link.hidden) count++;
      });
      groups.forEach((group, i) => {
        const label = group.querySelector("summary").textContent;
        const links = [...group.querySelectorAll(".nav-link-fp")];
        let visible = 0;
        links.forEach(link => {
          link.hidden = !normalize(label + " " + link.textContent).includes(query);
          if (!link.hidden) visible++;
        });
        group.hidden = !visible;
        if (query) group.open = visible > 0;
        else if (searching) group.open = previous[i];
        count += visible;
      });
      if (!query) searching = false;
      empty.hidden = count > 0;
    });
  }

  // Group rarely used row actions, but preserve their actual anchors, forms,
  // CSRF input, submitter semantics and existing confirmation handling.
  document.querySelectorAll(".table-modern .row-actions,.mobile-cards .row-actions").forEach(row => {
    const actions = [...row.children];
    actions.forEach(action => {
      for (const control of [action, ...action.querySelectorAll("button,a")]) {
        if (control.matches("a,button") && control.title && !control.getAttribute("aria-label")) control.setAttribute("aria-label",control.title);
      }
    });
    if (actions.length < 2) return;
    if (actions.length === 2 && !actions[1].matches(".btn-danger-soft,.btn-outline-danger") && !actions[1].querySelector(".btn-danger-soft,.btn-outline-danger")) return;
    if (row.closest("form")) return; // Do not change form control grouping.
    const more = document.createElement("details");
    more.className = "row-more";
    const summary = document.createElement("summary");
    summary.innerHTML = '<i class="bi bi-three-dots" aria-hidden="true"></i> بیشتر';
    const items = document.createElement("div");
    items.className = "row-more-items";
    actions.slice(1).forEach(action => {
      const control = action.matches("a,button") ? action : action.querySelector("button,a");
      if (control && !control.textContent.trim()) {
        const label = control.getAttribute("aria-label") || control.title;
        if (label) {
          const text = document.createElement("span");
          text.textContent = label;
          control.appendChild(text);
          control.classList.remove("btn-icon");
          control.classList.add("btn-sm");
        }
      }
      items.appendChild(action);
    });
    more.append(summary, items);
    row.appendChild(more);
  });

  // One visible section at a time for long forms. Hiding a section does not
  // disable or alter its fields; all form data still submits as one operation.
  document.querySelectorAll("main form").forEach((form, formIndex) => {
    const sections = [...form.querySelectorAll(":scope > .form-section")];
    if (sections.length < 2) return;
    const nav = document.createElement("div");
    nav.className = "workspace-form-nav";
    const buttons = document.createElement("div");
    buttons.className = "workspace-form-tabs";
    buttons.setAttribute("role","group");
    buttons.setAttribute("aria-label","بخش‌های فرم");
    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "btn btn-soft form-view-all";
    toggle.textContent = "نمایش همه";
    toggle.setAttribute("aria-pressed","false");
    let selected = sections.findIndex(section => section.querySelector(".field-invalid,.field-error,[aria-invalid=true]"));
    if (selected < 0) selected = 0;
    let all = false;
    const tabs = sections.map((section,i) => {
      const id = section.id || "workspace-form-"+formIndex+"-section-"+i;
      section.id = id;
      const titleEl = section.querySelector(".form-section-title");
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = titleEl?.textContent.trim() || ("بخش "+(i+1).toLocaleString("fa-IR"));
      button.setAttribute("aria-controls",id);
      button.setAttribute("aria-pressed","false");
      if (section.querySelector(".field-invalid,.field-error,[aria-invalid=true]")) button.classList.add("has-error");
      button.addEventListener("click", () => { selected=i; all=false; update(); });
      buttons.appendChild(button);
      return button;
    });
    function update() {
      sections.forEach((section,i) => {
        section.hidden = !all && i !== selected;
        tabs[i].setAttribute("aria-pressed", String(!all && i===selected));
      });
      toggle.textContent = all ? "نمایش مرحله‌ای" : "نمایش همه";
      toggle.setAttribute("aria-pressed",String(all));
    }
    toggle.addEventListener("click", () => {all = !all; update();});
    nav.append(buttons,toggle);
    form.insertBefore(nav,sections[0]);
    const note = document.createElement("p");
    note.className = "workspace-form-legend";
    note.textContent = "تغییرات همه بخش‌ها با دکمه ذخیره ثبت می‌شوند.";
    form.insertBefore(note,sections[0]);
    let invalidCycle = false;
    form.addEventListener("invalid", event => {
      const index = sections.findIndex(section => section.contains(event.target));
      if (index < 0 || all) return;
      if (invalidCycle && sections[index].hidden) { event.preventDefault(); return; }
      if (!invalidCycle) {
        selected = index; update();
        invalidCycle=true; setTimeout(() => {invalidCycle=false;},0);
      }
    },true);
    update();
  });

  document.querySelectorAll("[data-workspace-tabs]").forEach(w => {
    const tabs = [...w.querySelectorAll("[role=tab]")];
    const panels = tabs.map(tab => document.getElementById(tab.getAttribute("aria-controls")));
    if (!tabs.length || panels.some(panel => !panel)) return;
    function select(i,focus=false) {
      tabs.forEach((tab,j) => {
        tab.setAttribute("aria-selected",String(i===j)); tab.tabIndex=i===j?0:-1;
        panels[j].hidden=i!==j;
      });
      if (focus) tabs[i].focus();
    }
    tabs.forEach((tab,i) => {
      tab.addEventListener("click", () => select(i));
      tab.addEventListener("keydown",event => {
        let j;
        if (event.key==="ArrowLeft") j=(i+1)%tabs.length;
        else if (event.key==="ArrowRight") j=(i+tabs.length-1)%tabs.length;
        else if (event.key==="Home") j=0;
        else if (event.key==="End") j=tabs.length-1;
        else return;
        event.preventDefault(); select(j,true);
      });
    });
    select(0);
  });
})();

(() => {
  const form=document.getElementById("panel-bulk-form");
  if(!form)return;
  const boxes=[...document.querySelectorAll('input[name="ids"][form="panel-bulk-form"]')];
  const all=form.querySelector("[data-bulk-all]");
  const count=form.querySelector("[data-selection-count]");
  const action=form.querySelector("select[name=action]");
  const submit=form.querySelector("[data-bulk-submit]");
  const panel=form.querySelector("[data-bulk-action-panel]");
  function update(){
    const n=boxes.filter(b=>b.checked).length;
    all.checked=boxes.length>0&&n===boxes.length;
    all.indeterminate=n>0&&n<boxes.length;
    all.disabled=boxes.length===0;
    count.textContent=n.toLocaleString("fa-IR")+" انتخاب";
    submit.disabled=!n||!action.value;
    if(panel)panel.hidden=n===0;
    form.setAttribute("data-confirm",action.value?("«"+action.options[action.selectedIndex].textContent+"» روی "+n.toLocaleString("fa-IR")+" مورد انجام شود؟"):"عملیات روی موارد انتخاب‌شده انجام شود؟");
  }
  boxes.forEach(b=>b.addEventListener("change",update));
  all.addEventListener("change",()=>{boxes.forEach(b=>{b.checked=all.checked;});update();});
  action.addEventListener("change",update);
  update();
})();
