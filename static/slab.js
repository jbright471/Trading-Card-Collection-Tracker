// Graded slabs: label rendering and the grading fields shared by the dashboard and add page.
// Comics (game CMC) use their own 0.5-10.0 scale and a label type, stored after the grade ("9.8 SIGNATURE").
const SLAB_OPTIONS = JSON.parse(document.getElementById("gradeOptions")?.textContent || "{}");
const SLAB_GRADERS = {
  cards: new Map(SLAB_OPTIONS.cards || []),
  comics: new Map(SLAB_OPTIONS.comics || []),
};
const COMIC_LABEL_TYPES = SLAB_OPTIONS.label_types || [];

window.tcgSlab = {
  isComic(game) {
    return String(game || "").toUpperCase() === "CMC";
  },

  graders(game) {
    return this.isComic(game) ? SLAB_GRADERS.comics : SLAB_GRADERS.cards;
  },

  companyName(grader) {
    return grader === "GRADED" ? "Other / not sure" : grader;
  },

  // "10 BLACK" is stored as one grade but the label already says BLACK LABEL.
  number(grade) {
    return String(grade || "").split(" ")[0];
  },

  labelType(grade) {
    return String(grade || "").split(" ").slice(1).join(" ");
  },

  title(grader, grade, label) {
    return `${grader === "GRADED" ? "Graded" : grader} ${this.number(grade)} ${label}`;
  },

  labelHtml(grader, grade, label) {
    return `<span class="slab-label"><span class="slab-copy"><b>${window.tcgEscape(grader)}</b><small>${window.tcgEscape(label)}</small></span><strong>${window.tcgEscape(this.number(grade))}</strong></span>`;
  },

  // Put a case around (or take it off) an element that holds card or cover art.
  dress(art, slab) {
    art.querySelector(".slab-label")?.remove();
    art.classList.toggle("slab", Boolean(slab));
    ["grader", "grade", "comic", "labelType"].forEach(key => { delete art.dataset[key]; });
    if (!slab) return;
    art.dataset.grader = slab.grader;
    art.dataset.grade = slab.grade;
    if (slab.comic) {
      art.dataset.comic = "yes";
      art.dataset.labelType = this.labelType(slab.grade) || "UNIVERSAL";
    }
    art.insertAdjacentHTML("afterbegin", this.labelHtml(slab.grader, slab.grade, slab.label));
  },

  fieldsHtml(card = {}) {
    const comic = this.isComic(card.game);
    const companies = Array.from(this.graders(card.game).keys())
      .map(grader => `<option value="${grader}" ${grader === card.grader ? "selected" : ""}>${this.companyName(grader)}</option>`).join("");
    const currentType = comic ? this.labelType(card.grade) : "";
    const labelTypes = COMIC_LABEL_TYPES
      .map(([value, name]) => `<option value="${value}" ${value === currentType ? "selected" : ""}>${name}</option>`).join("");
    return `
      <div class="form-grid" data-slab-game="${comic ? "CMC" : "card"}">
        <label class="field-label">Grading company<select class="input" data-slab-field="grader"><option value="">Not graded</option>${companies}</select></label>
        <label class="field-label">Grade<select class="input" data-slab-field="grade"></select></label>
        ${comic ? `<label class="field-label">Label type<select class="input" data-slab-field="label_type">${labelTypes}</select></label>` : ""}
        <label class="field-label">Your own value / ${comic ? "comic" : "card"}<input class="input" data-slab-field="graded_value" type="number" min="0" step="0.01" placeholder="Blank = look it up" value="${card.graded_value == null ? "" : Number(card.graded_value).toFixed(2)}"></label>
        <label class="field-label">Cert number<input class="input" data-slab-field="cert" maxlength="32" pattern="[A-Za-z0-9\\-]+" title="Letters, numbers, and dashes" placeholder="Optional" value="${window.tcgEscapeAttr(card.cert || "")}"></label>
      </div>`;
  },

  // Keep the grade list in step with the company. onChange receives the current slab or null.
  bind(root, card, onChange) {
    const field = name => root.querySelector(`[data-slab-field="${name}"]`);
    const comic = root.querySelector("[data-slab-game]")?.dataset.slabGame === "CMC";
    const graders = comic ? SLAB_GRADERS.comics : SLAB_GRADERS.cards;
    const fallback = comic ? "9.8" : "10";
    const fillGrades = selected => {
      const grades = graders.get(field("grader").value) || [];
      field("grade").innerHTML = grades
        .map(([grade, label]) => `<option value="${grade}">${this.number(grade)} · ${label}</option>`).join("");
      if (grades.some(([grade]) => grade === selected)) field("grade").value = selected;
      else if (grades.some(([grade]) => grade === fallback)) field("grade").value = fallback;
      ["grade", "label_type", "graded_value", "cert"].forEach(name => {
        if (field(name)) field(name).disabled = grades.length === 0;
      });
    };
    field("grader").addEventListener("change", () => { fillGrades(field("grade").value); onChange?.(this.current(root)); });
    field("grade").addEventListener("change", () => onChange?.(this.current(root)));
    field("label_type")?.addEventListener("change", () => onChange?.(this.current(root)));
    fillGrades(comic ? this.number(card?.grade) : card?.grade);
  },

  current(root) {
    const value = name => root.querySelector(`[data-slab-field="${name}"]`)?.value.trim() || "";
    const grader = value("grader");
    if (!grader) return null;
    const comic = root.querySelector("[data-slab-game]")?.dataset.slabGame === "CMC";
    const number = value("grade");
    const kind = comic ? value("label_type") : "";
    const grades = (comic ? SLAB_GRADERS.comics : SLAB_GRADERS.cards).get(grader) || [];
    const label = (grades.find(([key]) => key === number) || ["", ""])[1];
    return {
      grader,
      grade: kind ? `${number} ${kind}` : number,
      label: kind ? `${label} ${kind}` : label,
      comic,
      graded_value: value("graded_value"),
      cert: value("cert"),
    };
  },

  // Sold listings are the quickest free check on what a specific slab goes for.
  soldUrl(card, slab) {
    let query;
    if (this.isComic(card.game)) {
      const kind = this.labelType(slab.grade).toLowerCase();
      query = [card.name, slab.grader === "GRADED" ? "graded" : slab.grader, this.number(slab.grade), kind].filter(Boolean).join(" ");
    } else {
      const id = String(card.editable_name || card.card_line || "").split("#")[1] || "";
      const number = id.trim().split("-").pop().replace(/^0+(?=\d)/, "");
      const grade = slab.grade.replace("BLACK", "black label").toLowerCase();
      query = [card.name, card.set, number, slab.grader === "GRADED" ? "graded" : slab.grader, grade].filter(Boolean).join(" ");
    }
    return `https://www.ebay.com/sch/i.html?${new URLSearchParams({ _nkw: query, LH_Sold: "1", LH_Complete: "1" })}`;
  },

  certUrl(card) {
    if (!card.cert) return "";
    const cert = encodeURIComponent(card.cert);
    if (this.isComic(card.game)) return card.grader === "CGC" ? `https://www.cgccomics.com/${cert}/` : "";
    if (card.grader === "PSA") return `https://www.psacard.com/cert/${cert}`;
    if (card.grader === "CGC") return `https://www.cgccards.com/certlookup/${cert}/`;
    return "";
  },
};
