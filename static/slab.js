// Graded-card slabs: label rendering and the grading fields shared by the dashboard and add page.
const SLAB_GRADERS = new Map(JSON.parse(document.getElementById("gradeOptions")?.textContent || "[]"));

window.tcgSlab = {
  companyName(grader) {
    return grader === "GRADED" ? "Other / not sure" : grader;
  },

  // "10 BLACK" is stored as one grade but the label already says BLACK LABEL.
  number(grade) {
    return String(grade || "").split(" ")[0];
  },

  title(grader, grade, label) {
    return `${grader === "GRADED" ? "Graded" : grader} ${this.number(grade)} ${label}`;
  },

  labelHtml(grader, grade, label) {
    return `<span class="slab-label"><span class="slab-copy"><b>${window.tcgEscape(grader)}</b><small>${window.tcgEscape(label)}</small></span><strong>${window.tcgEscape(this.number(grade))}</strong></span>`;
  },

  // Put a case around (or take it off) an element that holds card art.
  dress(art, slab) {
    art.querySelector(".slab-label")?.remove();
    art.classList.toggle("slab", Boolean(slab));
    if (!slab) {
      delete art.dataset.grader;
      delete art.dataset.grade;
      return;
    }
    art.dataset.grader = slab.grader;
    art.dataset.grade = slab.grade;
    art.insertAdjacentHTML("afterbegin", this.labelHtml(slab.grader, slab.grade, slab.label));
  },

  fieldsHtml(card = {}) {
    const companies = Array.from(SLAB_GRADERS.keys())
      .map(grader => `<option value="${grader}" ${grader === card.grader ? "selected" : ""}>${this.companyName(grader)}</option>`).join("");
    return `
      <div class="form-grid">
        <label class="field-label">Grading company<select class="input" data-slab-field="grader"><option value="">Not graded</option>${companies}</select></label>
        <label class="field-label">Grade<select class="input" data-slab-field="grade"></select></label>
        <label class="field-label">Your own value / card<input class="input" data-slab-field="graded_value" type="number" min="0" step="0.01" placeholder="Blank = look it up" value="${card.graded_value == null ? "" : Number(card.graded_value).toFixed(2)}"></label>
        <label class="field-label">Cert number<input class="input" data-slab-field="cert" maxlength="32" pattern="[A-Za-z0-9\\-]+" title="Letters, numbers, and dashes" placeholder="Optional" value="${window.tcgEscapeAttr(card.cert || "")}"></label>
      </div>`;
  },

  // Keep the grade list in step with the company. onChange receives the current slab or null.
  bind(root, card, onChange) {
    const field = name => root.querySelector(`[data-slab-field="${name}"]`);
    const fillGrades = selected => {
      const grades = SLAB_GRADERS.get(field("grader").value) || [];
      field("grade").innerHTML = grades
        .map(([grade, label]) => `<option value="${grade}">${this.number(grade)} · ${label}</option>`).join("");
      if (grades.some(([grade]) => grade === selected)) field("grade").value = selected;
      else if (grades.some(([grade]) => grade === "10")) field("grade").value = "10";
      ["grade", "graded_value", "cert"].forEach(name => { field(name).disabled = grades.length === 0; });
    };
    field("grader").addEventListener("change", () => { fillGrades(field("grade").value); onChange?.(this.current(root)); });
    field("grade").addEventListener("change", () => onChange?.(this.current(root)));
    fillGrades(card?.grade);
  },

  current(root) {
    const value = name => root.querySelector(`[data-slab-field="${name}"]`).value.trim();
    const grader = value("grader");
    if (!grader) return null;
    const grade = value("grade");
    const label = (SLAB_GRADERS.get(grader).find(([key]) => key === grade) || ["", ""])[1];
    return { grader, grade, label, graded_value: value("graded_value"), cert: value("cert") };
  },

  // Sold listings are the quickest free check on what a specific slab goes for.
  soldUrl(card, slab) {
    const id = String(card.editable_name || card.card_line || "").split("#")[1] || "";
    const number = id.trim().split("-").pop().replace(/^0+(?=\d)/, "");
    const grade = slab.grade.replace("BLACK", "black label").toLowerCase();
    const query = [card.name, card.set, number, slab.grader === "GRADED" ? "graded" : slab.grader, grade].filter(Boolean).join(" ");
    return `https://www.ebay.com/sch/i.html?${new URLSearchParams({ _nkw: query, LH_Sold: "1", LH_Complete: "1" })}`;
  },

  certUrl(card) {
    if (!card.cert) return "";
    const cert = encodeURIComponent(card.cert);
    if (card.grader === "PSA") return `https://www.psacard.com/cert/${cert}`;
    if (card.grader === "CGC") return `https://www.cgccards.com/certlookup/${cert}/`;
    return "";
  },
};
