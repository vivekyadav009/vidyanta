/* VIDYANTA — Offline-First Vanilla JS Application Controller */

(function () {
  "use strict";

  const BRAND = window.__BRAND__ || { name: "विद्यान्ता", ai_name: "Vidnyra", logo_text: "विद्यान्ता" };

  const VIEW_TITLES = {
    dashboard: "Dashboard",
    pyqs: "PYQ Explorer & Upload",
    syllabus: "Syllabus & Units",
    generator: "Paper Generator",
    ai: BRAND.ai_name || "Vidnyra",
    timetable: "Smart Calendar",
    pomodoro: "Pomodoro Clock",
    tasks: "To-Do List",
    analytics: "Progress Analytics",
    profile: "Account & Profile",
  };

  const _todayIso = new Date().toISOString().slice(0, 10);
  const _nowDate = new Date();

  const state = {
    currentView: "dashboard",
    authenticated: false,
    guestMode: false,
    hasAccess: false,
    health: { ai_configured: false },
    profile: null,
    managedCourses: [],
    semesters: [],
    activeSemesterId: null,
    activeSemesterNum: 3,
    subjects: [],
    overview: null,
    parsedPreview: [],
    previewRawText: "",
    previewFilename: "",
    replacePaperId: null,
    parsedSyllabusUnits: [],
    generatedPaper: null,
    activeConversationId: null,
    taskFilterStatus: "all",
    dashWeekOffset: 0,
    dashSelectedDate: _todayIso,
    calYear: _nowDate.getFullYear(),
    calMonth: _nowDate.getMonth(),
    calSelectedDate: _todayIso,
    calTasks: [],
    calSessions: [],
  };

  // -------------------- Helpers & Safe DOM --------------------

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clearNode(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function showBanner(message, type = "info") {
    const banner = document.getElementById("global-banner");
    const txt = document.getElementById("global-banner-text");
    banner.className = `banner ${type}`;
    txt.textContent = message;
  }

  function hideBanner() {
    document.getElementById("global-banner").className = "banner hidden";
  }

  async function apiFetch(url, options = {}) {
    const opts = Object.assign({ headers: {} }, options);
    if (opts.body && !(opts.body instanceof FormData) && !opts.headers["Content-Type"]) {
      opts.headers["Content-Type"] = "application/json";
    }
    const resp = await fetch(url, opts);
    const contentType = resp.headers.get("content-type") || "";
    const data = contentType.includes("application/json")
      ? await resp.json()
      : await resp.text();

    if (!resp.ok) {
      const errMsg = (data && data.error) ? data.error : `Request failed (${resp.status})`;
      throw new Error(errMsg);
    }
    return data;
  }

  const LATEX_SYMBOLS = {
    "\\alpha": "α", "\\beta": "β", "\\gamma": "γ", "\\delta": "δ", "\\epsilon": "ε", "\\varepsilon": "ε",
    "\\zeta": "ζ", "\\eta": "η", "\\theta": "θ", "\\vartheta": "ϑ", "\\iota": "ι", "\\kappa": "κ",
    "\\lambda": "λ", "\\mu": "μ", "\\nu": "ν", "\\xi": "ξ", "\\pi": "π", "\\rho": "ρ",
    "\\sigma": "σ", "\\tau": "τ", "\\upsilon": "υ", "\\phi": "φ", "\\varphi": "φ", "\\chi": "χ",
    "\\psi": "ψ", "\\omega": "ω",
    "\\Gamma": "Γ", "\\Delta": "Δ", "\\Theta": "Θ", "\\Lambda": "Λ", "\\Xi": "Ξ",
    "\\Pi": "Π", "\\Sigma": "Σ", "\\Upsilon": "Υ", "\\Phi": "Φ", "\\Psi": "Ψ", "\\Omega": "Ω",
    "\\infty": "∞", "\\sum": "∑", "\\prod": "∏", "\\int": "∫", "\\partial": "∂", "\\nabla": "∇",
    "\\le": "≤", "\\leq": "≤", "\\ge": "≥", "\\geq": "≥", "\\ne": "≠", "\\neq": "≠",
    "\\approx": "≈", "\\equiv": "≡", "\\cong": "≅", "\\sim": "∼", "\\propto": "∝",
    "\\times": "×", "\\cdot": "·", "\\div": "÷", "\\pm": "±", "\\mp": "∓", "\\star": "⋆",
    "\\to": "→", "\\rightarrow": "→", "\\leftarrow": "←", "\\leftrightarrow": "↔",
    "\\Rightarrow": "⇒", "\\Leftarrow": "⇐", "\\Leftrightarrow": "⇔", "\\mapsto": "↦",
    "\\in": "∈", "\\notin": "∉", "\\ni": "∋", "\\subset": "⊂", "\\subseteq": "⊆",
    "\\supset": "⊃", "\\supseteq": "⊇", "\\cup": "∪", "\\cap": "∩", "\\emptyset": "∅",
    "\\forall": "∀", "\\exists": "∃", "\\nexists": "∄", "\\land": "∧", "\\lor": "∨",
    "\\neg": "¬", "\\lnot": "¬", "\\therefore": "∴", "\\because": "∵",
    "\\lceil": "⌈", "\\rceil": "⌉", "\\lfloor": "⌊", "\\rfloor": "⌋",
    "\\langle": "⟨", "\\rangle": "⟩", "\\ldots": "…", "\\cdots": "⋯", "\\dots": "…",
    "\\log": "log", "\\lg": "lg", "\\ln": "ln", "\\sin": "sin", "\\cos": "cos", "\\tan": "tan",
    "\\max": "max", "\\min": "min", "\\mod": " mod ", "\\bmod": " mod ", "\\pmod": " mod ",
    "\\degree": "°", "\\circ": "∘", "\\angle": "∠", "\\perp": "⊥", "\\parallel": "∥",
    "\\{": "{", "\\}": "}", "\\%": "%", "\\_": "_", "\\&": "&", "\\,": " ", "\\;": " ", "\\:": " ", "\\quad": "  ", "\\qquad": "    ",
    "\\left": "", "\\right": ""
  };

  function _readBracedArg(str, idx) {
    while (idx < str.length && str[idx] === " ") idx++;
    if (idx >= str.length) return { content: "", nextIdx: idx };
    if (str[idx] !== "{") {
      return { content: str[idx], nextIdx: idx + 1 };
    }
    let depth = 0;
    const start = idx + 1;
    let i = idx;
    while (i < str.length) {
      if (str[i] === "\\" && i + 1 < str.length) {
        i += 2;
        continue;
      }
      if (str[i] === "{") depth++;
      else if (str[i] === "}") {
        depth--;
        if (depth === 0) {
          return { content: str.slice(start, i), nextIdx: i + 1 };
        }
      }
      i++;
    }
    return { content: str.slice(start), nextIdx: str.length };
  }

  function _appendMathExpr(parent, expr) {
    const s = String(expr || "");
    let i = 0;
    while (i < s.length) {
      const ch = s[i];
      if (ch === "\\") {
        // Check \frac{a}{b}, \sqrt{a}, \text{a}, \mathrm{a}, \mathbf{a}, \mathcal{O}
        const cmdMatch = /^\\([A-Za-z]+|[{}_%&,%:; ])/.exec(s.slice(i));
        if (cmdMatch) {
          const full = cmdMatch[0];
          const cmd = cmdMatch[1];
          i += full.length;
          if (cmd === "frac" || cmd === "dfrac" || cmd === "tfrac") {
            const num = _readBracedArg(s, i);
            const den = _readBracedArg(s, num.nextIdx);
            i = den.nextIdx;
            const frac = el("span", "ai-frac");
            const numEl = el("span", "ai-frac-num");
            _appendMathExpr(numEl, num.content);
            const denEl = el("span", "ai-frac-den");
            _appendMathExpr(denEl, den.content);
            frac.appendChild(numEl);
            frac.appendChild(denEl);
            parent.appendChild(frac);
            continue;
          }
          if (cmd === "sqrt") {
            const arg = _readBracedArg(s, i);
            i = arg.nextIdx;
            const wrap = el("span", "ai-sqrt");
            wrap.appendChild(document.createTextNode("√"));
            const rad = el("span", "ai-sqrt-rad");
            _appendMathExpr(rad, arg.content);
            wrap.appendChild(rad);
            parent.appendChild(wrap);
            continue;
          }
          if (["text", "textrm", "mathrm", "mathbf", "mathit", "mathsf", "mathcal", "operatorname", "boldsymbol"].includes(cmd)) {
            const arg = _readBracedArg(s, i);
            i = arg.nextIdx;
            if (cmd === "text" || cmd === "textrm" || cmd === "mathrm") {
              parent.appendChild(document.createTextNode(arg.content));
            } else {
              const span = el("span", cmd === "mathbf" || cmd === "boldsymbol" ? "math-bold" : null);
              _appendMathExpr(span, arg.content);
              parent.appendChild(span);
            }
            continue;
          }
          if (cmd === "\\") {
            parent.appendChild(document.createElement("br"));
            continue;
          }
          if (Object.prototype.hasOwnProperty.call(LATEX_SYMBOLS, full)) {
            if (LATEX_SYMBOLS[full]) parent.appendChild(document.createTextNode(LATEX_SYMBOLS[full]));
            continue;
          }
          parent.appendChild(document.createTextNode(cmd));
          continue;
        }
      }
      if (ch === "^" || ch === "_") {
        const arg = _readBracedArg(s, i + 1);
        i = arg.nextIdx;
        const script = document.createElement(ch === "^" ? "sup" : "sub");
        _appendMathExpr(script, arg.content);
        parent.appendChild(script);
        continue;
      }
      if (ch === "{") {
        const grp = _readBracedArg(s, i);
        i = grp.nextIdx;
        _appendMathExpr(parent, grp.content);
        continue;
      }
      if (ch === "}" || ch === "$") {
        i++;
        continue;
      }
      parent.appendChild(document.createTextNode(ch));
      i++;
    }
  }

  function _normalizeBareLatex(text) {
    return String(text || "").replace(/\\(alpha|beta|gamma|delta|epsilon|varepsilon|zeta|eta|theta|lambda|mu|pi|sigma|phi|omega|Gamma|Delta|Theta|Lambda|Pi|Sigma|Phi|Omega|infty|sum|prod|int|le|leq|ge|geq|ne|neq|approx|equiv|times|cdot|div|pm|to|rightarrow|leftarrow|leftrightarrow|Rightarrow|Leftrightarrow|in|notin|subset|subseteq|cup|cap|forall|exists|land|lor|neg|ldots|cdots)\b/g, (m) => LATEX_SYMBOLS[m] || m);
  }

  function _splitTableRow(line) {
    const trimmed = line.trim().replace(/^\|/, "").replace(/\|$/, "");
    return trimmed.split("|").map((c) => c.trim());
  }

  function _isTableSeparator(line) {
    const trimmed = line.trim();
    if (!trimmed.includes("|") && !/^[-:\s|]+$/.test(trimmed)) return false;
    const cells = _splitTableRow(trimmed);
    return cells.length >= 1 && cells.every((c) => /^:?-{2,}:?$/.test(c));
  }

  /**
   * Safe Markdown & Math-to-DOM renderer (100% self-hosted, never uses innerHTML on untrusted text).
   * Supports headings, fenced code blocks with copy button, display/inline LaTeX math,
   * Markdown tables, blockquotes, horizontal rules, ordered/unordered lists, bold, italic, and inline code.
   */
  function renderSafeMarkdown(container, text) {
    clearNode(container);
    container.classList.add("ai-markdown");
    const lines = String(text || "").replace(/\r\n/g, "\n").split("\n");
    let i = 0;

    while (i < lines.length) {
      const line = lines[i];
      const trimmed = line.trim();

      // 1. Fenced code block
      if (trimmed.startsWith("```")) {
        const lang = trimmed.slice(3).trim() || "code";
        const codeLines = [];
        i++;
        while (i < lines.length && !lines[i].trim().startsWith("```")) {
          codeLines.push(lines[i]);
          i++;
        }
        const codeStr = codeLines.join("\n");
        const wrap = el("div", "code-block-wrap");
        const bar = el("div", "code-block-header");
        bar.appendChild(el("span", "code-lang", lang));
        const copyBtn = el("button", "code-copy-btn", "Copy");
        copyBtn.type = "button";
        copyBtn.addEventListener("click", () => {
          if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(codeStr).then(() => {
              copyBtn.textContent = "Copied!";
              setTimeout(() => { copyBtn.textContent = "Copy"; }, 1400);
            }).catch(() => {});
          }
        });
        bar.appendChild(copyBtn);
        wrap.appendChild(bar);

        const pre = el("pre");
        pre.appendChild(el("code", null, codeStr));
        wrap.appendChild(pre);
        container.appendChild(wrap);
        i++;
        continue;
      }

      // 2. Display math block $$...$$ or \[...\]
      if (trimmed.startsWith("$$") || trimmed.startsWith("\\[")) {
        const isDollar = trimmed.startsWith("$$");
        const closeTok = isDollar ? "$$" : "\\]";
        let mathBody = "";
        const rest = trimmed.slice(2);
        if (rest.includes(closeTok)) {
          mathBody = rest.slice(0, rest.lastIndexOf(closeTok)).trim();
          i++;
        } else {
          const mathLines = rest ? [rest] : [];
          i++;
          while (i < lines.length && !lines[i].includes(closeTok)) {
            mathLines.push(lines[i]);
            i++;
          }
          if (i < lines.length) {
            const endPart = lines[i].slice(0, lines[i].indexOf(closeTok));
            if (endPart.trim()) mathLines.push(endPart);
            i++;
          }
          mathBody = mathLines.join("\n").trim();
        }
        const mBox = el("div", "math-block");
        _appendMathExpr(mBox, mathBody);
        container.appendChild(mBox);
        continue;
      }

      // 3. Horizontal rule
      if (/^([-*_])\1{2,}$/.test(trimmed)) {
        container.appendChild(el("hr", "ai-hr"));
        i++;
        continue;
      }

      // 4. Heading
      if (/^#{1,4}\s+/.test(trimmed)) {
        const clean = trimmed.replace(/^#{1,4}\s+/, "");
        const h = el("h4");
        _appendInlineFormatted(h, clean);
        container.appendChild(h);
        i++;
        continue;
      }

      // 5. Markdown Table (header line + separator line)
      if (trimmed.includes("|") && i + 1 < lines.length && _isTableSeparator(lines[i + 1])) {
        const headers = _splitTableRow(line);
        i += 2;
        const rows = [];
        while (i < lines.length && lines[i].trim().includes("|") && !_isTableSeparator(lines[i])) {
          rows.push(_splitTableRow(lines[i]));
          i++;
        }
        const tWrap = el("div", "ai-table-wrap");
        const table = el("table", "ai-table");
        const thead = el("thead");
        const htr = el("tr");
        headers.forEach((h) => {
          const th = el("th");
          _appendInlineFormatted(th, h);
          htr.appendChild(th);
        });
        thead.appendChild(htr);
        table.appendChild(thead);

        const tbody = el("tbody");
        rows.forEach((r) => {
          const tr = el("tr");
          headers.forEach((_, idx) => {
            const td = el("td");
            _appendInlineFormatted(td, r[idx] || "");
            tr.appendChild(td);
          });
          tbody.appendChild(tr);
        });
        table.appendChild(tbody);
        tWrap.appendChild(table);
        container.appendChild(tWrap);
        continue;
      }

      // 6. Blockquote
      if (/^\s*>\s?/.test(line)) {
        const bq = el("blockquote", "ai-blockquote");
        const bqLines = [];
        while (i < lines.length && /^\s*>\s?/.test(lines[i])) {
          bqLines.push(lines[i].replace(/^\s*>\s?/, ""));
          i++;
        }
        const p = el("p");
        _appendInlineFormatted(p, bqLines.join(" "));
        bq.appendChild(p);
        container.appendChild(bq);
        continue;
      }

      // 7. Ordered / Unordered lists
      if (/^\s*[-*•]\s+/.test(line) || /^\s*\d+[.)]\s+/.test(line)) {
        const isOrdered = /^\s*\d+[.)]\s+/.test(line);
        const listEl = el(isOrdered ? "ol" : "ul");
        const itemMatcher = isOrdered ? /^\s*\d+[.)]\s+/ : /^\s*[-*•]\s+/;
        while (i < lines.length && itemMatcher.test(lines[i])) {
          const itemText = lines[i].replace(itemMatcher, "");
          const li = el("li");
          _appendInlineFormatted(li, itemText);
          listEl.appendChild(li);
          i++;
        }
        container.appendChild(listEl);
        continue;
      }

      if (!trimmed) {
        i++;
        continue;
      }

      const p = el("p");
      _appendInlineFormatted(p, line);
      container.appendChild(p);
      i++;
    }
  }

  function _appendInlineFormatted(parent, text) {
    // Tokenize `code`, $math$, \(math\), **bold**, and *italic* safely via textContent & DOM nodes
    const regex = /(`[^`]+`|\\\([^)\n]+?\\\)|\$(?!\s)([^$\n]*?\S)\$(?!\d)|\*\*[^*\n]+\*\*|(?<!\*)\*[^*\n]+?\*(?!\*))/g;
    let lastIndex = 0;
    let match;
    while ((match = regex.exec(text)) !== null) {
      if (match.index > lastIndex) {
        parent.appendChild(document.createTextNode(_normalizeBareLatex(text.slice(lastIndex, match.index))));
      }
      const token = match[0];
      if (token.startsWith("`")) {
        parent.appendChild(el("code", null, token.slice(1, -1)));
      } else if (token.startsWith("\\(") && token.endsWith("\\)")) {
        const span = el("span", "math-inline");
        _appendMathExpr(span, token.slice(2, -2));
        parent.appendChild(span);
      } else if (token.startsWith("$") && token.endsWith("$")) {
        const span = el("span", "math-inline");
        _appendMathExpr(span, token.slice(1, -1));
        parent.appendChild(span);
      } else if (token.startsWith("**")) {
        const st = el("strong");
        _appendInlineFormatted(st, token.slice(2, -2));
        parent.appendChild(st);
      } else if (token.startsWith("*")) {
        const em = el("em");
        _appendInlineFormatted(em, token.slice(1, -1));
        parent.appendChild(em);
      }
      lastIndex = regex.lastIndex;
    }
    if (lastIndex < text.length) {
      parent.appendChild(document.createTextNode(_normalizeBareLatex(text.slice(lastIndex))));
    }
  }

  // -------------------- Navigation & Status --------------------

  function navigateTo(viewName) {
    if (!VIEW_TITLES[viewName]) viewName = "dashboard";
    state.currentView = viewName;

    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === viewName);
    });
    document.querySelectorAll(".view-section").forEach((sec) => {
      sec.classList.toggle("active", sec.id === `view-${viewName}`);
    });
    document.getElementById("topbar-page-title").textContent = VIEW_TITLES[viewName];

    // Close mobile sidebar if open
    document.getElementById("sidebar").classList.remove("open");
    document.getElementById("sidebar-backdrop").classList.add("hidden");

    // Load view data
    if (viewName === "dashboard") loadDashboard();
    else if (viewName === "pyqs") loadPyqsView();
    else if (viewName === "syllabus") loadSyllabusView();
    else if (viewName === "generator") loadGeneratorView();
    else if (viewName === "ai") loadAiView();
    else if (viewName === "timetable") loadTimetableView();
    else if (viewName === "pomodoro") loadPomodoroView();
    else if (viewName === "tasks") loadTasksView();
    else if (viewName === "analytics") loadAnalyticsView();
    else if (viewName === "profile") loadProfileView();
  }

  function applyTheme(theme) {
    const t = theme === "dark" ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", t);
    localStorage.setItem("scholara_theme", t);
    const moon = document.getElementById("icon-moon");
    const sun = document.getElementById("icon-sun");
    if (moon && sun) {
      moon.classList.toggle("hidden", t === "dark");
      sun.classList.toggle("hidden", t !== "dark");
    }
    if (state.currentView === "analytics") {
      loadAnalyticsView();
    }
  }

  function applyAccent(accent) {
    const allowed = ["blue", "emerald", "indigo", "rose"];
    const val = allowed.includes(accent) ? accent : "blue";
    document.documentElement.setAttribute("data-accent", val);
    localStorage.setItem("platform_accent", val);
    document.querySelectorAll("#accent-swatches .swatch").forEach((s) => {
      s.classList.toggle("active", s.dataset.accent === val);
    });
    if (state.currentView === "analytics") {
      loadAnalyticsView();
    }
  }

  function showGateBanner(msg, type = "error") {
    const b = document.getElementById("gate-banner");
    const txt = document.getElementById("gate-banner-text");
    if (!b || !txt) return;
    b.className = `banner ${type}`;
    txt.textContent = msg;
  }

  function populateSemesterDropdowns() {
    const topSel = document.getElementById("topbar-semester-switch");
    const upSel = document.getElementById("up-semester");
    if (topSel) {
      clearNode(topSel);
      (state.semesters || []).forEach((s) => {
        const lbl = s.status === "archived" ? `${s.name} (Archived)` : s.name;
        const opt = el("option", null, lbl);
        opt.value = String(s.id);
        opt.dataset.semNum = String(s.semester_number);
        topSel.appendChild(opt);
      });
      if (state.activeSemesterId) {
        topSel.value = String(state.activeSemesterId);
      }
    }
    if (upSel) {
      const prev = upSel.value;
      clearNode(upSel);
      const activeList = (state.semesters || []).filter((s) => s.status === "active");
      const list = activeList.length ? activeList : (state.semesters || []);
      list.forEach((s) => {
        const opt = el("option", null, `${s.name} (${s.academic_year})`);
        opt.value = String(s.semester_number);
        opt.dataset.semId = String(s.id);
        upSel.appendChild(opt);
      });
      if (prev && Array.from(upSel.options).some((o) => o.value === prev)) {
        upSel.value = prev;
      } else if (state.activeSemesterNum) {
        upSel.value = String(state.activeSemesterNum);
      }
    }
  }

  async function syncBootstrapData() {
    try {
      const health = await apiFetch("/api/health");
      state.health = health;
      state.authenticated = Boolean(health.authenticated);
      state.guestMode = Boolean(health.guest_mode);
      state.hasAccess = Boolean(health.has_access);

      const gate = document.getElementById("auth-gate");
      const shell = document.getElementById("app-shell");

      if (!state.hasAccess) {
        gate.classList.remove("hidden");
        shell.classList.add("hidden");
        return false;
      }

      gate.classList.add("hidden");
      shell.classList.remove("hidden");

      const [profData, subjData, semData] = await Promise.all([
        apiFetch("/api/profile"),
        apiFetch("/api/subjects"),
        apiFetch("/api/semesters"),
      ]);
      state.profile = profData.profile;
      state.subjects = subjData.subjects || [];
      state.semesters = semData.semesters || [];
      state.activeSemesterId = semData.active_semester_id || (state.profile && state.profile.active_semester_id);
      state.activeSemesterNum = semData.active_semester || (state.profile && state.profile.semester) || 3;
      populateSemesterDropdowns();
      renderSidebarProfile();
      populateSubjectDropdowns();
      return true;
    } catch (err) {
      showBanner(err.message, "error");
      return false;
    }
  }

  function populateCourseSemesters(courseSelectId, semesterSelectId, course, semesterId, semesterNumber) {
    const courseSelect = document.getElementById(courseSelectId);
    const semesterSelect = document.getElementById(semesterSelectId);
    const catalogCourse = state.managedCourses.find((item) => item.course === course);
    clearNode(semesterSelect);
    if (!catalogCourse || !catalogCourse.semesters.length) {
      const option = el("option", null, "No active semesters configured");
      option.value = "";
      semesterSelect.appendChild(option);
      semesterSelect.value = "";
      return;
    }

    catalogCourse.semesters.forEach((semester) => {
      const option = el("option", null, `${semester.name} (${semester.semester_number})`);
      option.value = String(semester.id);
      option.dataset.semesterNumber = String(semester.semester_number);
      semesterSelect.appendChild(option);
    });
    const selected = catalogCourse.semesters.find((item) =>
      (semesterId && item.id === Number(semesterId))
      || (!semesterId && item.semester_number === Number(semesterNumber))
    );
    semesterSelect.value = selected ? String(selected.id) : String(catalogCourse.semesters[0].id);
  }

  async function loadManagedCourses() {
    const data = await apiFetch("/api/courses");
    state.managedCourses = data.courses || [];
    [
      ["gate-guest-course", "gate-guest-sem"],
      ["gate-reg-course", "gate-reg-sem"],
      ["reg-course", "reg-sem"],
      ["prof-course", "prof-sem"],
    ].forEach(([courseSelectId, semesterSelectId]) => {
      const courseSelect = document.getElementById(courseSelectId);
      clearNode(courseSelect);
      if (!state.managedCourses.length) {
        const option = el("option", null, "No courses configured by administrator");
        option.value = "";
        courseSelect.appendChild(option);
        courseSelect.value = "";
        populateCourseSemesters(courseSelectId, semesterSelectId, "", null, null);
        return;
      }
      const placeholder = el("option", null, "Select a course");
      placeholder.value = "";
      courseSelect.appendChild(placeholder);
      state.managedCourses.forEach((item) => {
        const option = el("option", null, item.course);
        option.value = item.course;
        courseSelect.appendChild(option);
      });
      courseSelect.value = "";
      populateCourseSemesters(courseSelectId, semesterSelectId, "", null, null);
    });
    const guestButton = document.getElementById("btn-enter-guest");
    const guestHint = document.getElementById("gate-guest-course-hint");
    guestButton.disabled = state.managedCourses.length === 0;
    guestHint.textContent = state.managedCourses.length
      ? "Select your branch and semester to view matching administrator-uploaded papers."
      : "No active courses are configured yet. Ask the administrator to add a course and semester first.";
  }

  function selectManagedCourse(courseSelectId, semesterSelectId, course, semesterId, semesterNumber) {
    const courseSelect = document.getElementById(courseSelectId);
    const availableCourse = state.managedCourses.find((item) => item.course === course);
    courseSelect.value = availableCourse ? availableCourse.course : "";
    populateCourseSemesters(
      courseSelectId,
      semesterSelectId,
      courseSelect.value,
      semesterId,
      semesterNumber
    );
  }

  function renderSidebarProfile() {
    const collegeEl = document.getElementById("sidebar-college-name");
    const nameEl = document.getElementById("sidebar-user-name");
    const metaEl = document.getElementById("sidebar-user-meta");
    const btnEl = document.getElementById("btn-sidebar-auth");

    if (state.authenticated && state.profile) {
      if (state.profile.college_name) {
        collegeEl.textContent = state.profile.college_name;
        collegeEl.classList.remove("hidden");
      } else {
        collegeEl.textContent = "";
        collegeEl.classList.add("hidden");
      }
      nameEl.textContent = state.profile.display_name;
      metaEl.textContent = `${state.profile.course} • Sem ${state.profile.semester}`;
      btnEl.textContent = "Sign Out";
    } else if (state.guestMode) {
      collegeEl.textContent = "";
      collegeEl.classList.add("hidden");
      nameEl.textContent = "Guest";
      const course = state.profile && state.profile.course ? state.profile.course : "Course unavailable";
      const semester = state.profile && state.profile.semester ? ` • Sem ${state.profile.semester}` : "";
      metaEl.textContent = `${course}${semester} • Guest`;
      btnEl.textContent = "Sign In / Register";
    } else {
      collegeEl.textContent = "";
      collegeEl.classList.add("hidden");
      nameEl.textContent = "Guest";
      metaEl.textContent = "Sign in required";
      btnEl.textContent = "Sign In / Register";
    }
  }

  function populateSubjectDropdowns() {
    const dropdownIds = [
      { id: "gen-subject", includeAll: false },
      { id: "rep-filter-subject", includeAll: true, allLabel: "All Subjects" },
      { id: "syl-filter-subject", includeAll: true, allLabel: "All Subjects" },
      { id: "ai-subject-select", includeAll: true, allLabel: "All CSE Subjects" },
      { id: "task-subject", includeAll: true, allLabel: "General" },
      { id: "cal-task-subject", includeAll: true, allLabel: "General" },
      { id: "pomo-subject", includeAll: true, allLabel: "General Study" },
    ];
    dropdownIds.forEach((cfg) => {
      const sel = document.getElementById(cfg.id);
      if (!sel) return;
      const prev = sel.value;
      clearNode(sel);
      if (cfg.includeAll) {
        sel.appendChild(el("option", null, cfg.allLabel)).value = "";
      }
      state.subjects.forEach((s) => {
        const opt = el("option", null, `${s.code} — ${s.name}`);
        opt.value = s.code;
        sel.appendChild(opt);
      });
      if (prev) sel.value = prev;
    });
  }

  // -------------------- 1. Dashboard --------------------

  function _isoFromDate(dt) {
    const y = dt.getFullYear();
    const m = String(dt.getMonth() + 1).padStart(2, "0");
    const d = String(dt.getDate()).padStart(2, "0");
    return `${y}-${m}-${d}`;
  }

  function _itemsForDate(dateStr, tasks, sessions) {
    const dayTasks = (tasks || []).filter((t) => (t.due_date || "").slice(0, 10) === dateStr);
    const daySessions = (sessions || []).filter((s) => (s.date || "").slice(0, 10) === dateStr);
    return { dayTasks, daySessions, total: dayTasks.length + daySessions.length };
  }

  function _buildDayHoverPopover(dayTasks, daySessions, dateStr) {
    const pop = el("div", "cal-hover-popover");
    pop.appendChild(el("div", "cal-hover-title tabular", dateStr));
    if (!dayTasks.length && !daySessions.length) {
      pop.appendChild(el("div", "cal-hover-empty", "No tasks scheduled"));
      return pop;
    }
    dayTasks.slice(0, 5).forEach((t) => {
      const line = el("div", `cal-hover-item ${t.status === "completed" ? "done" : ""}`);
      line.appendChild(el("span", null, `${t.status === "completed" ? "✓" : "•"} ${t.title}`));
      pop.appendChild(line);
    });
    daySessions.slice(0, 3).forEach((s) => {
      const line = el("div", `cal-hover-item ${s.completed ? "done" : ""}`);
      line.appendChild(el("span", null, `${s.completed ? "✓" : "•"} ${s.subject_code}: ${s.topic}`));
      pop.appendChild(line);
    });
    const extra = (dayTasks.length + daySessions.length) - (Math.min(dayTasks.length, 5) + Math.min(daySessions.length, 3));
    if (extra > 0) {
      pop.appendChild(el("div", "cal-hover-empty", `+${extra} more`));
    }
    return pop;
  }

  function renderDashboardWeeklyCalendar(allTasks, allSessions, todayStr) {
    const strip = document.getElementById("dash-weekly-strip");
    const detail = document.getElementById("dash-week-selected-list");
    const rangeEl = document.getElementById("dash-week-range");
    if (!strip || !detail) return;

    const base = new Date(`${todayStr}T00:00:00`);
    const dayIdx = (base.getDay() + 6) % 7; // Monday = 0
    const weekStart = new Date(base);
    weekStart.setDate(base.getDate() - dayIdx + state.dashWeekOffset * 7);

    const days = [];
    for (let i = 0; i < 7; i++) {
      const d = new Date(weekStart);
      d.setDate(weekStart.getDate() + i);
      days.push(d);
    }

    const fmtOpts = { month: "short", day: "numeric" };
    if (rangeEl) {
      rangeEl.textContent = `${days[0].toLocaleDateString(undefined, fmtOpts)} – ${days[6].toLocaleDateString(undefined, fmtOpts)} • Hover or click any day`;
    }

    clearNode(strip);
    const dayNames = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
    days.forEach((d, idx) => {
      const iso = _isoFromDate(d);
      const { dayTasks, daySessions, total } = _itemsForDate(iso, allTasks, allSessions);
      const cell = el(
        "button",
        `dash-week-day ${iso === todayStr ? "today" : ""} ${iso === state.dashSelectedDate ? "selected" : ""}`
      );
      cell.type = "button";
      const top = el("div", "dash-week-day-top");
      top.appendChild(el("span", "dash-week-name", dayNames[idx]));
      if (total > 0) {
        top.appendChild(el("span", "dash-week-count tabular", String(total)));
      }
      cell.appendChild(top);
      cell.appendChild(el("div", "dash-week-num tabular", String(d.getDate())));

      const dots = el("div", "dash-week-chips");
      dayTasks.slice(0, 2).forEach((t) => {
        dots.appendChild(el("span", `dash-mini-pill ${t.status === "completed" ? "done" : t.priority}`, t.title));
      });
      if (!dayTasks.length && daySessions.length) {
        dots.appendChild(el("span", `dash-mini-pill ${daySessions[0].completed ? "done" : "medium"}`, daySessions[0].topic));
      }
      cell.appendChild(dots);
      cell.appendChild(_buildDayHoverPopover(dayTasks, daySessions, iso));

      cell.addEventListener("click", () => {
        state.dashSelectedDate = iso;
        renderDashboardWeeklyCalendar(allTasks, allSessions, todayStr);
      });
      strip.appendChild(cell);
    });

    // Render selected day checklist below weekly strip
    clearNode(detail);
    const selIso = state.dashSelectedDate || todayStr;
    const { dayTasks, daySessions } = _itemsForDate(selIso, allTasks, allSessions);
    const hdr = el("div", "row-actions", null);
    hdr.style.justifyContent = "space-between";
    hdr.style.marginBottom = "8px";
    hdr.appendChild(el("strong", "tabular", `Tasks on ${selIso}${selIso === todayStr ? " (Today)" : ""}`));
    const addLink = el("button", "btn btn-xs btn-outline", "+ Add on Date");
    addLink.type = "button";
    addLink.addEventListener("click", () => {
      state.calSelectedDate = selIso;
      const dt = new Date(`${selIso}T00:00:00`);
      state.calYear = dt.getFullYear();
      state.calMonth = dt.getMonth();
      navigateTo("timetable");
    });
    hdr.appendChild(addLink);
    detail.appendChild(hdr);

    if (!dayTasks.length && !daySessions.length) {
      detail.appendChild(el("div", "empty-state", `No tasks or sessions scheduled on ${selIso}. Click + Add on Date to schedule one.`));
      return;
    }

    const list = el("div", "subjects-list");
    dayTasks.forEach((t) => {
      const row = el("div", `task-row ${t.status === "completed" ? "completed" : ""}`);
      const left = el("div", "row-actions");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = t.status === "completed";
      cb.addEventListener("change", async () => {
        await apiFetch(`/api/tasks/${t.id}`, {
          method: "PUT",
          body: JSON.stringify({ status: cb.checked ? "completed" : "pending" }),
        });
        loadDashboard();
      });
      left.appendChild(cb);
      left.appendChild(el("span", "task-title-text", t.title));
      row.appendChild(left);
      const pClass = t.priority === "high" ? "badge-red" : t.priority === "medium" ? "badge-amber" : "badge-muted";
      row.appendChild(el("span", `badge ${pClass}`, t.priority.toUpperCase()));
      list.appendChild(row);
    });
    daySessions.forEach((s) => {
      list.appendChild(_buildSessionRow(s, () => loadDashboard()));
    });
    detail.appendChild(list);
  }

  async function loadDashboard() {
    try {
      const [overview, sessionsData, allTasksData] = await Promise.all([
        apiFetch("/api/analytics/overview"),
        apiFetch("/api/timetable/sessions"),
        apiFetch("/api/tasks"),
      ]);
      state.overview = overview;
      const k = overview.kpis;
      const allTasks = allTasksData.tasks || [];
      const allSessions = sessionsData.sessions || [];
      const todayTasks = allTasks.filter((t) => (t.due_date || "").slice(0, 10) === overview.today);
      const todayTasksDone = todayTasks.filter((t) => t.status === "completed").length;

      document.getElementById("kpi-total-pyqs").textContent = k.total_pyqs;
      document.getElementById("kpi-pyqs-sub").textContent =
        `${k.practiced_pyqs} practiced • ${k.bookmarked_pyqs} bookmarked`;
      document.getElementById("kpi-tasks-pending").textContent = k.tasks_pending;
      document.getElementById("kpi-tasks-sub").textContent =
        `${k.tasks_completed} completed • ${k.tasks_total} total`;

      const todayTotal = k.today_sessions_total + todayTasks.length;
      const todayDone = k.today_sessions_completed + todayTasksDone;
      document.getElementById("kpi-today-done").textContent = todayDone;
      document.getElementById("kpi-today-total").textContent = todayTotal;
      document.getElementById("kpi-today-sub").textContent =
        `${todayTasks.length} calendar task(s) for ${overview.today}`;

      document.getElementById("dash-all-tasks-link").textContent = `All Tasks (${k.tasks_pending})`;

      const badge = document.getElementById("nav-tasks-badge");
      badge.textContent = k.tasks_pending;
      badge.classList.toggle("hidden", k.tasks_pending === 0);

      renderDashboardWeeklyCalendar(allTasks, allSessions, overview.today);

      // Priority Tasks
      const taskBox = document.getElementById("dash-priority-tasks");
      clearNode(taskBox);
      const pending = allTasks.filter((t) => t.status !== "completed").slice(0, 5);
      if (pending.length === 0) {
        taskBox.appendChild(el("div", "empty-state", "No pending tasks. You are all caught up!"));
      } else {
        pending.forEach((t) => {
          const row = el("div", "task-row");
          const left = el("div", "row-actions");
          const cb = document.createElement("input");
          cb.type = "checkbox";
          cb.checked = t.status === "completed";
          cb.addEventListener("change", async () => {
            await apiFetch(`/api/tasks/${t.id}`, {
              method: "PUT",
              body: JSON.stringify({ status: cb.checked ? "completed" : "pending" }),
            });
            loadDashboard();
          });
          left.appendChild(cb);
          const titleSpan = el("span", "task-title-text", t.title);
          left.appendChild(titleSpan);
          row.appendChild(left);

          const pClass = t.priority === "high" ? "badge-red" : t.priority === "medium" ? "badge-amber" : "badge-muted";
          row.appendChild(el("span", `badge ${pClass}`, t.priority.toUpperCase()));
          taskBox.appendChild(row);
        });
      }
    } catch (err) {
      showBanner(err.message, "error");
    }
  }

  // -------------------- 2. PYQ Explorer & .txt Upload --------------------

  function loadPyqsView() {
    fetchAndRenderPyqs();
    fetchAndRenderRepeated();
    fetchAndRenderUploadedPapers();
  }

  function _renderSubjectCards(cards, activeSubject) {
    const box = document.getElementById("pyq-subject-cards");
    if (!box) return;
    clearNode(box);
    if (!cards || !cards.length) return;

    const allTile = el("button", `subject-card-tile ${!activeSubject ? "active" : ""}`);
    allTile.appendChild(el("div", "sc-code", "ALL SUBJECTS"));
    allTile.appendChild(el("div", "sc-name", "All Uploaded Subjects"));
    const totalQs = cards.reduce((acc, c) => acc + c.question_count, 0);
    allTile.appendChild(el("div", "sc-meta tabular", `${cards.length} subjects • ${totalQs} questions`));
    allTile.addEventListener("click", () => {
      document.getElementById("pyq-filter-subject").value = "";
      fetchAndRenderPyqs();
    });
    box.appendChild(allTile);

    cards.forEach((c) => {
      const tile = el("button", `subject-card-tile ${activeSubject === c.code ? "active" : ""}`);
      tile.appendChild(el("div", "sc-code", `${c.code} • SEM ${c.semester}`));
      tile.appendChild(el("div", "sc-name", c.name));
      tile.appendChild(
        el(
          "div",
          "sc-meta tabular",
          `${c.paper_count} paper(s) • ${c.question_count} Qs • Years: ${c.years.join(", ")}`
        )
      );
      tile.addEventListener("click", () => {
        document.getElementById("pyq-filter-subject").value = c.code;
        fetchAndRenderPyqs();
      });
      box.appendChild(tile);
    });
  }

  async function fetchAndRenderPyqs() {
    const params = new URLSearchParams();
    const subj = document.getElementById("pyq-filter-subject").value;
    const year = document.getElementById("pyq-filter-year").value;
    const unit = document.getElementById("pyq-filter-unit").value;
    const marks = document.getElementById("pyq-filter-marks").value;
    const qtype = document.getElementById("pyq-filter-type").value;
    const search = document.getElementById("pyq-filter-search").value.trim();
    const repOnly = document.getElementById("pyq-toggle-repeated").checked;
    const bmOnly = document.getElementById("pyq-toggle-bookmarked").checked;
    const groupBySubject = document.getElementById("pyq-toggle-group-subject").checked;
    const groupByYear = document.getElementById("pyq-toggle-group-year").checked;

    if (subj) params.set("subject_code", subj);
    if (year) params.set("year", year);
    if (unit) params.set("unit", unit);
    if (marks) params.set("marks", marks);
    if (qtype) params.set("question_type", qtype);
    if (search) params.set("search", search);
    if (repOnly) params.set("repeated_only", "true");
    if (bmOnly) params.set("bookmarked_only", "true");

    try {
      const data = await apiFetch(`/api/pyqs?${params.toString()}`);
      _updatePyqFacetSelects(data.facets);
      _renderSubjectCards(data.subject_cards, subj);
      document.getElementById("pyq-results-count").textContent = `${data.total} questions`;

      const container = document.getElementById("pyq-list-container");
      clearNode(container);

      if (!data.pyqs.length) {
        const empty = el("div", "empty-state");
        if (data.summary && data.summary.total_in_db === 0) {
          empty.appendChild(el("p", null, "No exam papers uploaded yet. Upload a .pdf or .txt exam paper to populate your subject-wise PYQ bank."));
          const upBtn = el("button", "btn btn-primary mt-8", "Upload Paper (.pdf / .txt)");
          upBtn.addEventListener("click", () => _switchPyqTab("upload"));
          empty.appendChild(upBtn);
        } else {
          empty.textContent = "No PYQs match the selected filters.";
        }
        container.appendChild(empty);
        return;
      }

      if (groupBySubject) {
        const grouped = new Map();
        data.pyqs.forEach((q) => {
          const key = `${q.subject_code} — ${q.subject_name}`;
          if (!grouped.has(key)) grouped.set(key, []);
          grouped.get(key).push(q);
        });
        grouped.forEach((items, subjLabel) => {
          container.appendChild(el("div", "subject-group-header", `${subjLabel} (${items.length} questions)`));
          items.forEach((q) => container.appendChild(_buildPyqCard(q)));
        });
      } else if (groupByYear) {
        const grouped = new Map();
        data.pyqs.forEach((q) => {
          if (!grouped.has(q.year)) grouped.set(q.year, []);
          grouped.get(q.year).push(q);
        });
        grouped.forEach((items, yr) => {
          container.appendChild(el("div", "year-group-header", `Academic Year ${yr} (${items.length} questions)`));
          items.forEach((q) => container.appendChild(_buildPyqCard(q)));
        });
      } else {
        data.pyqs.forEach((q) => container.appendChild(_buildPyqCard(q)));
      }
    } catch (err) {
      showBanner(err.message, "error");
    }
  }

  async function openPaperModalView(paper) {
    const modal = document.getElementById("paper-modal");
    const title = document.getElementById("paper-modal-title");
    const sub = document.getElementById("paper-modal-sub");
    const body = document.getElementById("paper-modal-body");
    title.textContent = `${paper.subject_name} (${paper.year})`;
    sub.textContent = `${paper.subject_code} • Semester ${paper.semester} • ${paper.question_count} questions`;
    clearNode(body);
    body.appendChild(el("div", "empty-state", "Loading extracted questions..."));
    modal.classList.remove("hidden");
    try {
      const data = await apiFetch(`/api/pyqs/papers/${paper.id}/questions`);
      clearNode(body);
      const qs = data.questions || [];
      if (!qs.length) {
        body.appendChild(el("div", "empty-state", "No questions found for this paper."));
        return;
      }
      qs.forEach((q, idx) => {
        const item = el("div", "preview-item mb-8");
        const top = el("div", "row-actions mb-8");
        top.appendChild(el("strong", null, `Q${idx + 1}`));
        if (q.unit !== null && q.unit !== undefined) top.appendChild(el("span", "badge badge-muted", `Unit ${q.unit}`));
        if (q.marks !== null && q.marks !== undefined) top.appendChild(el("span", "badge badge-muted", `${q.marks}M`));
        top.appendChild(el("span", "badge badge-blue", q.question_type || "Theory"));

        const ta = document.createElement("textarea");
        ta.rows = 2;
        ta.value = q.question_text || "";

        const acts = el("div", "row-actions mt-8");
        const saveBtn = el("button", "btn btn-xs btn-primary", "Save Edit");
        saveBtn.addEventListener("click", async () => {
          await apiFetch(`/api/pyqs/${q.id}`, {
            method: "PUT",
            body: JSON.stringify({ question_text: ta.value }),
          });
          showBanner("Question updated.", "success");
          loadPyqsView();
        });
        const delBtn = el("button", "btn btn-xs btn-danger-outline", "Delete Question");
        delBtn.addEventListener("click", async () => {
          await apiFetch(`/api/pyqs/${q.id}`, { method: "DELETE" });
          item.remove();
          showBanner("Question deleted.", "info");
          loadPyqsView();
        });
        acts.appendChild(saveBtn);
        acts.appendChild(delBtn);

        item.appendChild(top);
        item.appendChild(ta);
        item.appendChild(acts);
        body.appendChild(item);
      });
    } catch (err) {
      clearNode(body);
      body.appendChild(el("div", "empty-state", err.message));
    }
  }

  function openPaperModalEdit(paper) {
    const modal = document.getElementById("paper-modal");
    const title = document.getElementById("paper-modal-title");
    const sub = document.getElementById("paper-modal-sub");
    const body = document.getElementById("paper-modal-body");
    title.textContent = "Edit Paper Details";
    sub.textContent = `${paper.subject_code} — update metadata cleanly`;
    clearNode(body);

    const form = document.createElement("form");
    const grid = el("div", "form-grid-2");

    const fName = el("div", "field field-span-2");
    fName.appendChild(el("label", null, "Subject Name *"));
    const inpName = document.createElement("input");
    inpName.type = "text";
    inpName.value = paper.subject_name || "";
    inpName.required = true;
    fName.appendChild(inpName);

    const fYear = el("div", "field");
    fYear.appendChild(el("label", null, "Academic Year *"));
    const inpYear = document.createElement("input");
    inpYear.type = "number";
    inpYear.min = "2000";
    inpYear.max = "2035";
    inpYear.value = String(paper.year || 2025);
    inpYear.required = true;
    fYear.appendChild(inpYear);

    const fSem = el("div", "field");
    fSem.appendChild(el("label", null, "Semester *"));
    const selSem = document.createElement("select");
    (state.semesters || []).filter((s) => s.status === "active").forEach((s) => {
      const o = el("option", null, s.name);
      o.value = String(s.id);
      o.dataset.semNum = String(s.semester_number);
      selSem.appendChild(o);
    });
    if (paper.semester_id) selSem.value = String(paper.semester_id);
    fSem.appendChild(selSem);

    grid.appendChild(fName);
    grid.appendChild(fYear);
    grid.appendChild(fSem);
    form.appendChild(grid);

    const acts = el("div", "row-actions mt-16");
    acts.appendChild(el("button", "btn btn-primary btn-sm", "Save Changes"));
    form.appendChild(acts);

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const chosenOpt = selSem.selectedOptions[0];
        const r = await apiFetch(`/api/pyqs/papers/${paper.id}`, {
          method: "PUT",
          body: JSON.stringify({
            subject_name: inpName.value.trim(),
            year: Number(inpYear.value),
            semester_id: chosenOpt ? Number(chosenOpt.value) : undefined,
            semester: chosenOpt ? Number(chosenOpt.dataset.semNum) : paper.semester,
          }),
        });
        modal.classList.add("hidden");
        showBanner(r.message || "Paper updated.", "success");
        await syncBootstrapData();
        loadPyqsView();
      } catch (err) {
        showBanner(err.message, "error");
      }
    });

    body.appendChild(form);
    modal.classList.remove("hidden");
  }

  async function fetchAndRenderUploadedPapers() {
    const box = document.getElementById("uploaded-papers-list");
    if (!box) return;
    try {
      const data = await apiFetch("/api/pyqs/papers");
      clearNode(box);
      const papers = data.papers || [];
      if (!papers.length) {
        box.appendChild(el("div", "empty-state", "No exam papers uploaded yet for this semester."));
        return;
      }
      papers.forEach((p) => {
        const row = el("div", "history-row");
        const info = el("div");
        info.appendChild(el("div", "profile-name", `${p.subject_name} (${p.year})`));
        const dateStr = p.created_at ? new Date(p.created_at).toLocaleDateString() : "Saved";
        info.appendChild(
          el("div", "card-subtitle tabular", `${p.subject_code} • Semester ${p.semester} • ${p.question_count} questions • ${dateStr}`)
        );
        row.appendChild(info);

        const acts = el("div", "row-actions");
        const viewBtn = el("button", "btn btn-xs btn-outline", "View Questions");
        viewBtn.addEventListener("click", () => openPaperModalView(p));
        acts.appendChild(viewBtn);

        const canManage = state.guestMode ? p.id > 0 : p.user_id !== null;
        if (canManage) {
          const editBtn = el("button", "btn btn-xs btn-outline", "Edit");
          editBtn.addEventListener("click", () => openPaperModalEdit(p));

          const repBtn = el("button", "btn btn-xs btn-outline", "Reprocess");
          repBtn.addEventListener("click", async () => {
            try {
              const res = await apiFetch(`/api/pyqs/papers/${p.id}/reprocess`, { method: "POST" });
              state.parsedPreview = res.parsed_questions || [];
              state.previewRawText = res.raw_text || "";
              state.previewFilename = p.source_filename || "reprocessed_paper.txt";
              state.replacePaperId = p.id;
              document.getElementById("up-subject-code").value = p.subject_code || "";
              document.getElementById("up-subject-name").value = p.subject_name || "";
              document.getElementById("up-year").value = p.year || 2025;
              document.getElementById("up-semester").value = String(p.semester || 3);
              renderPreviewQuestions();
              showBanner(`Reprocessed ${state.parsedPreview.length} questions. Review and click Confirm & Save to update.`, "info");
            } catch (err) {
              showBanner(err.message, "error");
            }
          });

          const delBtn = el("button", "btn btn-xs btn-danger-outline", "Delete");
          delBtn.addEventListener("click", async () => {
            if (!window.confirm(`Delete ${p.subject_name} (${p.year}) and its ${p.question_count} questions?`)) return;
            await apiFetch(`/api/pyqs/papers/${p.id}`, { method: "DELETE" });
            showBanner(`Deleted paper ${p.subject_name} (${p.year}).`, "info");
            await syncBootstrapData();
            loadPyqsView();
          });

          acts.appendChild(editBtn);
          acts.appendChild(repBtn);
          acts.appendChild(delBtn);
        }
        row.appendChild(acts);
        box.appendChild(row);
      });
    } catch (err) {
      showBanner(err.message, "error");
    }
  }

  function _updatePyqFacetSelects(facets) {
    if (!facets) return;
    const subjSel = document.getElementById("pyq-filter-subject");
    const prevSubj = subjSel.value;
    clearNode(subjSel);
    subjSel.appendChild(el("option", null, "All Subjects")).value = "";
    (facets.subjects || []).forEach((s) => {
      const opt = el("option", null, `${s.code} — ${s.name}`);
      opt.value = s.code;
      subjSel.appendChild(opt);
    });
    if (prevSubj) subjSel.value = prevSubj;

    const yearSel = document.getElementById("pyq-filter-year");
    const prevYear = yearSel.value;
    clearNode(yearSel);
    yearSel.appendChild(el("option", null, "All Years")).value = "";
    (facets.years || []).forEach((yr) => {
      const opt = el("option", null, String(yr));
      opt.value = String(yr);
      yearSel.appendChild(opt);
    });
    if (prevYear) yearSel.value = prevYear;
  }

  function _buildPyqCard(q) {
    const card = el("div", "pyq-card");
    const top = el("div", "pyq-card-top");
    const badges = el("div", "pyq-badges");

    badges.appendChild(el("span", "badge badge-blue", `${q.subject_code} • ${q.year}`));
    if (q.unit !== null && q.unit !== undefined) {
      badges.appendChild(el("span", "badge badge-muted", `Unit ${q.unit}`));
    }
    if (q.marks !== null && q.marks !== undefined) {
      badges.appendChild(el("span", "badge badge-muted tabular", `${q.marks} Marks`));
    }
    badges.appendChild(el("span", "badge badge-muted", q.question_type || "Theory"));

    if (q.repetition && q.repetition.is_repeated) {
      badges.appendChild(el("span", "badge badge-amber", q.repetition.label));
    }

    top.appendChild(badges);
    top.appendChild(el("span", "card-subtitle", q.topic));
    card.appendChild(top);

    card.appendChild(el("p", "pyq-question-text", q.question_text));

    const actions = el("div", "pyq-card-actions");
    const leftActs = el("div", "row-actions");

    const statusSel = el("select", "compact-select");
    [
      { val: "", label: "Mark Status..." },
      { val: "Practiced", label: "Practiced" },
      { val: "Revised", label: "Revised" },
      { val: "Confident", label: "Confident" },
    ].forEach((optInfo) => {
      const o = el("option", null, optInfo.label);
      o.value = optInfo.val;
      statusSel.appendChild(o);
    });
    statusSel.value = q.practice_status || "";
    statusSel.addEventListener("change", async () => {
      try {
        await apiFetch(`/api/pyqs/${q.id}/progress`, {
          method: "POST",
          body: JSON.stringify({ status: statusSel.value || "none" }),
        });
        showBanner("Practice status saved locally.", "success");
      } catch (err) {
        showBanner(err.message, "error");
      }
    });
    leftActs.appendChild(statusSel);

    const bmBtn = el("button", `btn btn-xs ${q.bookmarked ? "btn-primary" : "btn-outline"}`, q.bookmarked ? "Bookmarked" : "Bookmark");
    const noteDrawer = el("div", `pyq-note-drawer ${q.bookmarked ? "" : "hidden"}`);
    const noteInput = document.createElement("input");
    noteInput.type = "text";
    noteInput.placeholder = "Private revision note for this PYQ...";
    noteInput.value = q.bookmark_notes || "";
    const saveNoteBtn = el("button", "btn btn-xs btn-primary", "Save Note");
    saveNoteBtn.addEventListener("click", async () => {
      try {
        await apiFetch(`/api/pyqs/${q.id}/bookmark`, {
          method: "POST",
          body: JSON.stringify({ action: "save", notes: noteInput.value }),
        });
        showBanner("Revision note saved.", "success");
      } catch (err) {
        showBanner(err.message, "error");
      }
    });
    noteDrawer.appendChild(noteInput);
    noteDrawer.appendChild(saveNoteBtn);

    bmBtn.addEventListener("click", async () => {
      try {
        const res = await apiFetch(`/api/pyqs/${q.id}/bookmark`, {
          method: "POST",
          body: JSON.stringify(q.bookmarked ? { action: "remove" } : { action: "save", notes: noteInput.value }),
        });
        q.bookmarked = res.bookmarked;
        bmBtn.textContent = q.bookmarked ? "Bookmarked" : "Bookmark";
        bmBtn.className = `btn btn-xs ${q.bookmarked ? "btn-primary" : "btn-outline"}`;
        noteDrawer.classList.toggle("hidden", !q.bookmarked);
      } catch (err) {
        showBanner(err.message, "error");
      }
    });
    leftActs.appendChild(bmBtn);

    const solveBtn = el("button", "btn btn-xs btn-outline", `Ask ${BRAND.ai_name}`);
    solveBtn.addEventListener("click", () => {
      const mode = (q.marks !== null && q.marks <= 2) ? "2-Mark Answer" : "7-Mark Answer";
      openAiWithPrompt(q.question_text, q.subject_code, mode);
    });

    actions.appendChild(leftActs);
    actions.appendChild(solveBtn);
    card.appendChild(actions);
    card.appendChild(noteDrawer);
    return card;
  }

  async function fetchAndRenderRepeated() {
    try {
      const subj = document.getElementById("rep-filter-subject").value;
      const repOnly = document.getElementById("rep-toggle-only").checked;
      const params = new URLSearchParams({ limit: "30", repeated_only: String(repOnly) });
      if (subj) params.set("subject_code", subj);

      const data = await apiFetch(`/api/pyqs/repeated?${params.toString()}`);
      const box = document.getElementById("repeated-topics-container");
      clearNode(box);
      const list = data.repeated_topics || [];
      if (!list.length) {
        box.appendChild(
          el("div", "empty-state", repOnly ? "No repeated questions detected yet. Upload papers from multiple years or uncheck Repeated Only." : "No questions uploaded yet.")
        );
        return;
      }
      const table = el("table", "data-table");
      const thead = el("thead");
      const hr = el("tr");
      ["Subject & Sem", "Unit", "Marks", "Frequency & Match", "Question, Years & Action"].forEach((h) => hr.appendChild(el("th", null, h)));
      thead.appendChild(hr);
      table.appendChild(thead);

      const tbody = el("tbody");
      list.forEach((item) => {
        const tr = el("tr");
        tr.appendChild(el("td", null, `${item.subject_code} (Sem ${item.semester})`));
        tr.appendChild(el("td", "tabular", item.unit !== null && item.unit !== undefined ? `Unit ${item.unit}` : "—"));
        tr.appendChild(el("td", "tabular", item.marks !== null && item.marks !== undefined ? `${item.marks}M` : "—"));

        const freqTd = el("td");
        freqTd.appendChild(el("div", null)).appendChild(
          el("span", `badge ${item.frequency >= 2 ? "badge-amber" : "badge-muted"}`, item.label)
        );
        if (item.frequency >= 2 && item.similarity_percent) {
          const simDiv = el("div", "mt-8");
          simDiv.appendChild(el("span", "badge badge-blue tabular", `${item.similarity_percent}% match`));
          freqTd.appendChild(simDiv);
        }
        tr.appendChild(freqTd);

        const qTd = el("td");
        qTd.appendChild(el("strong", null, item.topic));
        qTd.appendChild(el("div", "card-subtitle", item.sample_question));

        const variants = item.variants || [];
        if (variants.length > 1) {
          const det = document.createElement("details");
          det.className = "mt-8";
          const sum = document.createElement("summary");
          sum.style.cursor = "pointer";
          sum.style.fontSize = "12px";
          sum.style.fontWeight = "600";
          sum.textContent = `View all ${variants.length} yearly occurrences`;
          det.appendChild(sum);
          const vList = el("div", "rep-variants-list");
          variants.forEach((v, idx) => {
            const vRow = el("div", "row-actions mt-4");
            const mTxt = v.marks !== null && v.marks !== undefined ? ` • ${v.marks}M` : "";
            vRow.appendChild(el("span", null, `[${v.year}${mTxt}] ${v.question_text}`));
            if (idx > 0) {
              const splitBtn = el("button", "btn btn-xs btn-outline", "Unlink");
              splitBtn.addEventListener("click", async () => {
                await apiFetch("/api/pyqs/repeated/override", {
                  method: "POST",
                  body: JSON.stringify({ pyq_id_a: variants[0].id, pyq_id_b: v.id, action: "unlink" }),
                });
                showBanner("Cluster updated.", "info");
                fetchAndRenderRepeated();
              });
              vRow.appendChild(splitBtn);
            }
            vList.appendChild(vRow);
          });
          det.appendChild(vList);
          qTd.appendChild(det);
        }

        const actRow = el("div", "row-actions mt-8");
        const askBtn = el("button", "btn btn-xs btn-outline", `Ask ${BRAND.ai_name}`);
        askBtn.addEventListener("click", () => {
          openAiWithPrompt(item.sample_question, item.subject_code, (item.marks !== null && item.marks <= 2) ? "2-Mark Answer" : "7-Mark Answer");
        });
        actRow.appendChild(askBtn);
        qTd.appendChild(actRow);
        qTd.appendChild(actRow);

        tr.appendChild(qTd);
        tbody.appendChild(tr);
      });
      table.appendChild(tbody);
      box.appendChild(table);
    } catch (err) {
      showBanner(err.message, "error");
    }
  }

  // -------------------- 2B. Syllabus & Units --------------------

  async function loadSyllabusView() {
    const upBtn = document.getElementById("btn-toggle-syl-upload");
    const upPanel = document.getElementById("syllabus-upload-panel");
    const cSel = document.getElementById("syl-filter-course");
    const sSel = document.getElementById("syl-filter-subject");
    const container = document.getElementById("syllabus-list-container");

    const readOnly = state.guestMode || !state.authenticated;
    if (upBtn) upBtn.classList.toggle("hidden", readOnly);
    if (upPanel && readOnly) upPanel.classList.add("hidden");
    if (cSel) cSel.classList.remove("hidden");
    if (sSel) sSel.classList.remove("hidden");

    try {
      const course = cSel.value;
      const subj = sSel.value;
      const params = new URLSearchParams();
      if (course) params.set("course", course);
      if (subj) params.set("subject_code", subj);

      const data = await apiFetch(`/api/syllabus?${params.toString()}`);

      // Update course filter
      const prevC = cSel.value;
      clearNode(cSel);
      cSel.appendChild(el("option", null, "All Courses")).value = "";
      (data.courses || []).forEach((c) => {
        const o = el("option", null, c);
        o.value = c;
        cSel.appendChild(o);
      });
      if (prevC) cSel.value = prevC;

      clearNode(container);
      const subjects = data.subjects || [];
      if (!subjects.length) {
        const empty = el("div", "card empty-state");
        empty.appendChild(el("p", null, readOnly
          ? "No shared syllabus is available for this semester yet."
          : "No course syllabus uploaded yet. Click + Upload Syllabus to add unit-wise topics."));
        container.appendChild(empty);
        return;
      }

      subjects.forEach((s) => {
        const card = el("div", "card");
        const hdr = el("div", "card-header");
        const titleWrap = el("div");
        titleWrap.appendChild(el("h2", "card-title", `${s.subject_code} — ${s.subject_name}`));
        titleWrap.appendChild(
          el("div", "card-subtitle tabular", `${s.course} • Sem ${s.semester} • ${s.completed_topics}/${s.total_topics} topics completed (${s.progress_percent}%)`)
        );
        if (readOnly) {
          titleWrap.appendChild(el("div", "card-subtitle", "Shared syllabus — view only"));
        }
        hdr.appendChild(titleWrap);

        if (!readOnly && (s.units || []).some((u) => u.user_id !== null)) {
          const delBtn = el("button", "btn btn-xs btn-danger-outline", "Delete My Syllabus");
          delBtn.addEventListener("click", async () => {
            await apiFetch(`/api/syllabus/${encodeURIComponent(s.subject_code)}`, { method: "DELETE" });
            showBanner(`Removed your syllabus for ${s.subject_code}.`, "info");
            loadSyllabusView();
          });
          hdr.appendChild(delBtn);
        }
        card.appendChild(hdr);

        const track = el("div", "syl-progress-track");
        const fill = el("div", "syl-progress-fill");
        fill.style.width = `${s.progress_percent}%`;
        track.appendChild(fill);
        card.appendChild(track);

        const uGrid = el("div", "syl-units-grid");
        (s.units || []).forEach((u) => {
          const uTopics = u.topics || [];
          const doneSet = new Set(u.completed_topics || []);
          const doneCount = uTopics.filter((t) => doneSet.has(t)).length;
          const allTicked = uTopics.length > 0 && doneCount >= uTopics.length;

          const uCard = el("div", "syl-unit-card");
          const uTop = el("div", "syl-unit-top");
          const uTitleWrap = el("div");
          uTitleWrap.appendChild(el("strong", null, `Unit ${u.unit_number}: ${u.unit_title}`));
          uTitleWrap.appendChild(
            el("div", "card-subtitle tabular", `${doneCount}/${uTopics.length} topics ticked`)
          );
          uTop.appendChild(uTitleWrap);

          const uActions = el("div", "syl-unit-actions");
          uActions.appendChild(el("span", "badge badge-blue tabular", `${u.pyq_count || 0} PYQs`));
          if (!readOnly && u.user_id !== null) {
            const tickAllBtn = el("button", "btn btn-xs btn-outline", allTicked ? "Clear Unit" : "Tick All");
            tickAllBtn.type = "button";
            tickAllBtn.addEventListener("click", async () => {
              await apiFetch(`/api/syllabus/units/${u.id}/toggle-all`, {
                method: "POST",
                body: JSON.stringify({ completed: !allTicked }),
              });
              loadSyllabusView();
            });
            uActions.appendChild(tickAllBtn);
          }
          uTop.appendChild(uActions);
          uCard.appendChild(uTop);

          const chapters = (u.chapters && u.chapters.length)
            ? u.chapters
            : [{ chapter: u.unit_title, topics: uTopics }];

          chapters.forEach((ch) => {
            const cBlock = el("div", "syl-chapter-block");
            if (chapters.length > 1 || (ch.chapter && ch.chapter !== u.unit_title)) {
              cBlock.appendChild(el("div", "syl-chapter-title", ch.chapter));
            }
            const chipsWrap = el("div", "syl-chips-wrap");
            (ch.topics || []).forEach((topic) => {
              const isDone = doneSet.has(topic);
              const chip = el("button", `syl-chip ${isDone ? "ticked" : ""}`);
              chip.type = "button";
              chip.setAttribute("aria-pressed", String(isDone));
              chip.appendChild(el("span", "syl-chip-box", isDone ? "✓" : ""));
              chip.appendChild(el("span", "syl-chip-label", topic));
              if (!readOnly && u.user_id !== null) {
                chip.addEventListener("click", async () => {
                  await apiFetch(`/api/syllabus/units/${u.id}/toggle-topic`, {
                    method: "POST",
                    body: JSON.stringify({ topic }),
                  });
                  loadSyllabusView();
                });
              } else {
                chip.disabled = true;
              }
              chipsWrap.appendChild(chip);
            });
            cBlock.appendChild(chipsWrap);
            uCard.appendChild(cBlock);
          });

          uGrid.appendChild(uCard);
        });
        card.appendChild(uGrid);
        container.appendChild(card);
      });
    } catch (err) {
      showBanner(err.message, "error");
    }
  }

  async function handleParseSyllabus() {
    const fileInp = document.getElementById("syl-file-input");
    const rawText = document.getElementById("syl-raw-text").value;
    const parseBtn = document.getElementById("btn-syl-parse");
    const origText = parseBtn ? parseBtn.textContent : "Upload & Render Syllabus";
    if (parseBtn) {
      parseBtn.disabled = true;
      parseBtn.textContent = "Parsing Chapters...";
    }
    try {
      let res;
      if (fileInp.files && fileInp.files[0]) {
        const fd = new FormData();
        fd.append("file", fileInp.files[0]);
        res = await apiFetch("/api/syllabus/parse-preview", { method: "POST", body: fd });
      } else {
        res = await apiFetch("/api/syllabus/parse-preview", {
          method: "POST",
          body: JSON.stringify({ raw_text: rawText }),
        });
      }
      state.parsedSyllabusUnits = res.units || [];
      const dm = res.detected_meta || {};
      if (dm.subject_code && !document.getElementById("syl-code").value) document.getElementById("syl-code").value = dm.subject_code;
      if (dm.subject_name && !document.getElementById("syl-name").value) document.getElementById("syl-name").value = dm.subject_name;
      if (dm.semester) document.getElementById("syl-semester").value = dm.semester;

      const box = document.getElementById("syl-preview-box");
      clearNode(box);
      const saveBtn = document.getElementById("btn-syl-save");
      saveBtn.classList.toggle("hidden", !state.parsedSyllabusUnits.length);

      state.parsedSyllabusUnits.forEach((u) => {
        const item = el("div", "preview-item");
        item.appendChild(el("div", "profile-name", `Unit ${u.unit_number}: ${u.unit_title}`));
        item.appendChild(el("div", "card-subtitle", (u.topics || []).join(" • ")));
        box.appendChild(item);
      });

      // Auto-save & render immediately if Subject Code & Name are already known
      const scVal = document.getElementById("syl-code").value.trim();
      const snVal = document.getElementById("syl-name").value.trim();
      if (state.parsedSyllabusUnits.length && scVal && snVal) {
        await handleSaveSyllabus();
        return;
      }

      showBanner(`Parsed ${state.parsedSyllabusUnits.length} syllabus units. Fill Subject Code & Name, then click Save Syllabus.`, "info");
    } catch (err) {
      showBanner(err.message, "error");
    } finally {
      if (parseBtn) {
        parseBtn.disabled = false;
        parseBtn.textContent = origText;
      }
    }
  }

  async function handleSaveSyllabus() {
    try {
      const res = await apiFetch("/api/syllabus/import", {
        method: "POST",
        body: JSON.stringify({
          course: document.getElementById("syl-course").value,
          semester: Number(document.getElementById("syl-semester").value),
          subject_code: document.getElementById("syl-code").value,
          subject_name: document.getElementById("syl-name").value,
          units: state.parsedSyllabusUnits,
        }),
      });
      showBanner(res.message, "success");
      state.parsedSyllabusUnits = [];
      document.getElementById("syl-file-input").value = "";
      document.getElementById("syl-raw-text").value = "";
      document.getElementById("btn-syl-save").classList.add("hidden");
      document.getElementById("syllabus-upload-panel").classList.add("hidden");
      await syncBootstrapData();
      loadSyllabusView();
    } catch (err) {
      showBanner(err.message, "error");
    }
  }

  // .pdf / .txt Parse & Import
  async function handleParsePreview() {
    const fileInput = document.getElementById("up-file-input");
    if (!fileInput || !fileInput.files || !fileInput.files[0]) {
      showBanner("Please choose a .pdf or .txt exam paper file first.", "error");
      return;
    }

    try {
      const fd = new FormData();
      fd.append("file", fileInput.files[0]);
      const res = await apiFetch("/api/pyqs/parse-preview", { method: "POST", body: fd });
      state.parsedPreview = res.parsed_questions || [];
      state.previewRawText = res.raw_text || "";
      state.previewFilename = res.filename || "uploaded.pdf";
      state.replacePaperId = null;

      // Auto-populate detected metadata from PDF/TXT header
      const dm = res.detected_meta || {};
      if (dm.subject_code) document.getElementById("up-subject-code").value = dm.subject_code;
      if (dm.subject_name) document.getElementById("up-subject-name").value = dm.subject_name;
      if (dm.semester && Array.from(document.getElementById("up-semester").options).some((o) => o.value === String(dm.semester))) {
        document.getElementById("up-semester").value = String(dm.semester);
      }
      if (dm.year) document.getElementById("up-year").value = dm.year;

      renderPreviewQuestions();
      showBanner(`Parsed ${state.parsedPreview.length} questions from ${state.previewFilename}. Review and click Confirm & Save.`, "info");
    } catch (err) {
      showBanner(err.message, "error");
    }
  }

  function renderPreviewQuestions() {
    const container = document.getElementById("preview-questions-container");
    const confirmBtn = document.getElementById("btn-confirm-import");
    const statusTxt = document.getElementById("preview-status-text");
    clearNode(container);

    if (!state.parsedPreview.length) {
      confirmBtn.classList.add("hidden");
      statusTxt.textContent = "Upload a .pdf or .txt paper to review and edit extracted questions before saving.";
      container.appendChild(el("div", "empty-state", "No parsed questions in preview."));
      return;
    }

    confirmBtn.classList.remove("hidden");
    statusTxt.textContent = `${state.parsedPreview.length} questions ready for import from ${state.previewFilename}`;

    state.parsedPreview.forEach((item, idx) => {
      const box = el("div", "preview-item");
      const ctrls = el("div", "preview-item-controls");

      const secSel = el("select");
      [{ val: "", lbl: "Sec —" }, { val: "A", lbl: "Sec A" }, { val: "B", lbl: "Sec B" }, { val: "C", lbl: "Sec C" }].forEach((s) => {
        const o = el("option", null, s.lbl);
        o.value = s.val;
        secSel.appendChild(o);
      });
      secSel.value = item.section || "";
      secSel.addEventListener("change", () => { item.section = secSel.value || null; });

      const unitSel = el("select");
      unitSel.appendChild(el("option", null, "Unit —")).value = "";
      [1, 2, 3, 4, 5].forEach((u) => {
        const o = el("option", null, `Unit ${u}`);
        o.value = String(u);
        unitSel.appendChild(o);
      });
      unitSel.value = item.unit !== null && item.unit !== undefined ? String(item.unit) : "";
      unitSel.addEventListener("change", () => { item.unit = unitSel.value ? Number(unitSel.value) : null; });

      const marksInp = document.createElement("input");
      marksInp.type = "number";
      marksInp.min = "1";
      marksInp.max = "30";
      marksInp.placeholder = "Marks";
      marksInp.value = item.marks !== null && item.marks !== undefined ? String(item.marks) : "";
      marksInp.addEventListener("change", () => { item.marks = marksInp.value ? Number(marksInp.value) : null; });

      const typeSel = el("select");
      ["Definition", "Theory", "Algorithm", "Numerical"].forEach((t) => {
        const o = el("option", null, t);
        o.value = t;
        typeSel.appendChild(o);
      });
      typeSel.value = item.question_type || "Theory";
      typeSel.addEventListener("change", () => { item.question_type = typeSel.value; });

      const rmBtn = el("button", "btn btn-xs btn-danger-outline", "Remove");
      rmBtn.addEventListener("click", () => {
        state.parsedPreview.splice(idx, 1);
        renderPreviewQuestions();
      });

      ctrls.appendChild(secSel);
      ctrls.appendChild(unitSel);
      ctrls.appendChild(marksInp);
      ctrls.appendChild(typeSel);
      ctrls.appendChild(rmBtn);

      const ta = document.createElement("textarea");
      ta.rows = 2;
      ta.value = item.question_text || "";
      ta.addEventListener("input", () => { item.question_text = ta.value; });

      box.appendChild(ctrls);
      box.appendChild(ta);
      container.appendChild(box);
    });
  }

  async function handleConfirmImport() {
    try {
      const semSel = document.getElementById("up-semester");
      const chosenOpt = semSel.selectedOptions[0];
      const payload = {
        university: "AKTU",
        course: document.getElementById("up-course").value,
        semester: Number(semSel.value),
        semester_id: chosenOpt && chosenOpt.dataset.semId ? Number(chosenOpt.dataset.semId) : undefined,
        year: Number(document.getElementById("up-year").value),
        subject_code: document.getElementById("up-subject-code").value,
        subject_name: document.getElementById("up-subject-name").value,
        source_filename: state.previewFilename,
        raw_text: state.previewRawText,
        questions: state.parsedPreview,
        replace_paper_id: state.replacePaperId || undefined,
      };
      const res = await apiFetch("/api/pyqs/import", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      showBanner(res.message, "success");
      state.parsedPreview = [];
      state.replacePaperId = null;
      renderPreviewQuestions();
      document.getElementById("up-file-input").value = "";
      await syncBootstrapData();
      _switchPyqTab("browse");
      loadPyqsView();
    } catch (err) {
      showBanner(err.message, "error");
    }
  }

  function _switchPyqTab(tabName) {
    document.querySelectorAll("#pyq-subtabs .tab-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.pyqTab === tabName);
    });
    document.querySelectorAll(".pyq-tab-pane").forEach((p) => {
      p.classList.toggle("active", p.id === `pyq-tab-${tabName}`);
    });
  }

  // -------------------- 3. Random Paper Generator --------------------

  async function loadGeneratorView() {
    loadPaperHistory();
    try {
      const data = await apiFetch("/api/pyqs");
      const yrSel = document.getElementById("gen-year-filter");
      if (yrSel && data.facets) {
        const prev = yrSel.value;
        clearNode(yrSel);
        yrSel.appendChild(el("option", null, "All Years")).value = "";
        (data.facets.years || []).forEach((y) => {
          const o = el("option", null, String(y));
          o.value = String(y);
          yrSel.appendChild(o);
        });
        if (prev) yrSel.value = prev;
      }
    } catch (_e) {
      // Ignore if empty
    }
  }

  function _updateCustomMarksSummary() {
    const tot =
      Number(document.getElementById("gen-cnt-a").value || 0) * Number(document.getElementById("gen-mrk-a").value || 0) +
      Number(document.getElementById("gen-cnt-b").value || 0) * Number(document.getElementById("gen-mrk-b").value || 0) +
      Number(document.getElementById("gen-cnt-c").value || 0) * Number(document.getElementById("gen-mrk-c").value || 0);
    const out = document.getElementById("gen-custom-total-marks");
    if (out) out.textContent = `Target Total: ${tot} Marks`;
  }

  async function handleGeneratePaper() {
    const subjectCode = document.getElementById("gen-subject").value;
    const units = Array.from(document.querySelectorAll("#gen-units-group input:checked")).map((c) => Number(c.value));
    const pattern = document.getElementById("gen-pattern").value;
    const typeVal = document.getElementById("gen-type-filter").value;
    const yearVal = document.getElementById("gen-year-filter").value;
    const modeRadio = document.querySelector('input[name="gen-mode"]:checked');
    const prioritizeRepeated = modeRadio ? modeRadio.value === "repeated" : true;

    const payload = {
      subject_code: subjectCode,
      units: units,
      pattern: pattern,
      prioritize_repeated: prioritizeRepeated,
      question_types: typeVal ? typeVal.split(",") : [],
      year: yearVal ? Number(yearVal) : null,
    };
    if (pattern === "custom") {
      payload.section_counts = {
        A: Number(document.getElementById("gen-cnt-a").value),
        B: Number(document.getElementById("gen-cnt-b").value),
        C: Number(document.getElementById("gen-cnt-c").value),
      };
      payload.section_marks = {
        A: Number(document.getElementById("gen-mrk-a").value),
        B: Number(document.getElementById("gen-mrk-b").value),
        C: Number(document.getElementById("gen-mrk-c").value),
      };
    }

    try {
      const paper = await apiFetch("/api/papers/generate", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      state.generatedPaper = paper;
      renderGeneratedPaper();
      if (paper.warnings && paper.warnings.length) {
        showBanner(paper.warnings.join(" "), "info");
      }
    } catch (err) {
      showBanner(err.message, "error");
    }
  }

  function renderGeneratedPaper() {
    const container = document.getElementById("gen-paper-preview");
    const saveBtn = document.getElementById("btn-save-paper");
    const exportBtn = document.getElementById("btn-export-paper-txt");
    const printBtn = document.getElementById("btn-print-paper");
    const showCitations = document.getElementById("gen-toggle-citations").checked;

    clearNode(container);
    const paper = state.generatedPaper;
    if (!paper) {
      saveBtn.disabled = true;
      exportBtn.disabled = true;
      printBtn.disabled = true;
      container.appendChild(el("div", "empty-state", "No paper generated yet."));
      return;
    }

    saveBtn.disabled = false;
    exportBtn.disabled = false;
    printBtn.disabled = false;

    const header = el("div", "exam-paper-header");
    const topMeta = el("div", "exam-paper-meta tabular");
    topMeta.appendChild(el("span", null, `Subject Code: ${paper.subject_code}`));
    topMeta.appendChild(el("span", null, `B.TECH (SEM ${paper.semester || "-"}) THEORY EXAMINATION`));
    header.appendChild(topMeta);
    header.appendChild(el("h3", "mt-8", (paper.subject_name || paper.title).toUpperCase()));
    const meta = el("div", "exam-paper-meta tabular");
    meta.appendChild(el("span", null, `TIME: ${paper.time_allowed || "3 HRS"}`));
    meta.appendChild(el("span", null, `M.MARKS: ${paper.total_marks}`));
    header.appendChild(meta);
    header.appendChild(el("div", "card-subtitle mt-8", "Note: Attempt all Sections. In case of any missing data; choose suitably."));
    container.appendChild(header);

    const _buildQuestionCell = (q) => {
      const td = el("td");
      td.appendChild(el("div", null, q.question_text));
      if (showCitations) {
        td.appendChild(el("div", "exam-citation-tag", q.citation));
      }
      const akRow = el("div", "row-actions mt-8 no-print");
      const akBtn = el("button", "btn btn-xs btn-outline", "Generate AI Answer Key");
      const akBox = el("div", "answer-key-box hidden");
      akBtn.addEventListener("click", async () => {
        try {
          akBtn.disabled = true;
          akBtn.textContent = "Generating...";
          const res = await apiFetch("/api/papers/answer-key", {
            method: "POST",
            body: JSON.stringify({
              question_text: q.question_text,
              subject_code: q.subject_code,
              marks: q.marks,
            }),
          });
          akBox.classList.remove("hidden");
          renderSafeMarkdown(akBox, res.answer);
        } catch (err) {
          showBanner(err.message, "error");
        } finally {
          akBtn.disabled = false;
          akBtn.textContent = "Generate AI Answer Key";
        }
      });
      akRow.appendChild(akBtn);
      td.appendChild(akRow);
      td.appendChild(akBox);
      return td;
    };

    const _buildSectionTable = (questions, labelFn) => {
      const table = el("table", "exam-table");
      const thead = el("thead");
      const hr = el("tr");
      hr.appendChild(el("th", "col-qno", "Q no."));
      hr.appendChild(el("th", null, "Question"));
      hr.appendChild(el("th", "col-co", "CO / Unit"));
      hr.appendChild(el("th", "col-marks", "Marks"));
      thead.appendChild(hr);
      table.appendChild(thead);

      const tbody = el("tbody");
      questions.forEach((q, idx) => {
        const tr = el("tr");
        tr.appendChild(el("td", "col-qno tabular", labelFn(q, idx)));
        tr.appendChild(_buildQuestionCell(q));
        tr.appendChild(el("td", "col-co tabular", q.co || `CO${q.unit}`));
        tr.appendChild(el("td", "col-marks tabular", String(q.marks)));
        tbody.appendChild(tr);
      });
      table.appendChild(tbody);
      return table;
    };

    (paper.sections || []).forEach((sec) => {
      const secBlock = el("div", "exam-section-block");
      const secTitle = el("div", "exam-section-title");
      secTitle.appendChild(el("span", null, sec.title));
      secTitle.appendChild(el("span", "tabular", sec.instruction || `${sec.section_total_marks} Marks`));
      secBlock.appendChild(secTitle);

      if (sec.groups && sec.groups.length) {
        sec.groups.forEach((grp) => {
          const gBar = el("div", "exam-group-bar");
          gBar.appendChild(el("span", null, `${grp.question_number}. Attempt any one part of the following:`));
          gBar.appendChild(el("span", "tabular", "07 × 1 = 07"));
          secBlock.appendChild(gBar);
          secBlock.appendChild(
            _buildSectionTable(grp.parts || [], (_q, idx) => `${chrLabel(idx)}.`)
          );
        });
      } else {
        secBlock.appendChild(
          _buildSectionTable(sec.questions || [], (_q, idx) => `${chrLabel(idx)}.`)
        );
      }

      container.appendChild(secBlock);
    });
  }

  function chrLabel(idx) {
    return String.fromCharCode(97 + idx);
  }

  async function loadPaperHistory() {
    try {
      const data = await apiFetch("/api/papers/history");
      const list = document.getElementById("gen-history-list");
      clearNode(list);
      const rows = data.history || [];
      if (!rows.length) {
        list.appendChild(el("div", "empty-state", "No saved mock papers yet."));
        return;
      }
      rows.forEach((r) => {
        const row = el("div", "history-row");
        const info = el("div");
        info.appendChild(el("div", "profile-name", r.title));
        info.appendChild(el("div", "card-subtitle tabular", `${r.question_count} Qs • ${r.total_marks} Marks`));
        row.appendChild(info);

        const acts = el("div", "row-actions");
        const loadBtn = el("button", "btn btn-xs btn-outline", "Open");
        loadBtn.addEventListener("click", async () => {
          const detail = await apiFetch(`/api/papers/history/${r.id}`);
          state.generatedPaper = detail;
          renderGeneratedPaper();
        });
        const delBtn = el("button", "btn btn-xs btn-danger-outline", "Del");
        delBtn.addEventListener("click", async () => {
          await apiFetch(`/api/papers/history/${r.id}`, { method: "DELETE" });
          loadPaperHistory();
        });
        acts.appendChild(loadBtn);
        acts.appendChild(delBtn);
        row.appendChild(acts);
        list.appendChild(row);
      });
    } catch (err) {
      showBanner(err.message, "error");
    }
  }

  // -------------------- 4. AI Doubt Solver --------------------

  function openAiWithPrompt(promptText, subjectCode, mode) {
    navigateTo("ai");
    if (subjectCode) document.getElementById("ai-subject-select").value = subjectCode;
    if (mode) document.getElementById("ai-mode-select").value = mode;
    document.getElementById("ai-prompt-input").value = promptText;
    document.getElementById("ai-prompt-input").focus();
  }

  async function loadAiView() {
    await refreshConversationList();
    if (state.activeConversationId) {
      await loadConversationMessages(state.activeConversationId);
    } else {
      renderAiEmptyChat();
    }
  }

  async function refreshConversationList() {
    try {
      const data = await apiFetch("/api/ai/conversations");
      const list = document.getElementById("ai-conversations-list");
      clearNode(list);
      const convs = data.conversations || [];
      if (!convs.length) {
        list.appendChild(el("div", "empty-state", "No saved doubts yet."));
        return;
      }
      convs.forEach((c) => {
        const item = el("div", `ai-conv-item ${c.id === state.activeConversationId ? "active" : ""}`);
        const title = el("span", "ai-conv-title", c.title);
        item.appendChild(title);
        item.addEventListener("click", () => {
          state.activeConversationId = c.id;
          refreshConversationList();
          loadConversationMessages(c.id);
        });

        const delBtn = el("button", "btn btn-xs btn-outline", "×");
        delBtn.addEventListener("click", async (e) => {
          e.stopPropagation();
          await apiFetch(`/api/ai/conversations/${c.id}`, { method: "DELETE" });
          if (state.activeConversationId === c.id) state.activeConversationId = null;
          loadAiView();
        });
        item.appendChild(delBtn);
        list.appendChild(item);
      });
    } catch (err) {
      showBanner(err.message, "error");
    }
  }

  async function loadConversationMessages(convId) {
    try {
      const data = await apiFetch(`/api/ai/conversations/${convId}`);
      const conv = data.conversation;
      if (conv.subject_code) document.getElementById("ai-subject-select").value = conv.subject_code;
      if (conv.mode) document.getElementById("ai-mode-select").value = conv.mode;

      const box = document.getElementById("ai-messages-container");
      clearNode(box);
      if (!conv.messages || !conv.messages.length) {
        renderAiEmptyChat();
        return;
      }
      conv.messages.forEach((m) => box.appendChild(_buildAiMessageNode(m)));
      box.scrollTop = box.scrollHeight;
    } catch (err) {
      showBanner(err.message, "error");
    }
  }

  function renderAiEmptyChat() {
    const box = document.getElementById("ai-messages-container");
    clearNode(box);
    box.appendChild(
      el(
        "div",
        "empty-state",
        `Ask ${BRAND.ai_name} anything about your subjects, uploaded exam papers, or engineering concepts.`
      )
    );
  }

  function _buildAiMessageNode(m) {
    const wrap = el("div", `ai-msg ${m.role}`);
    const modelSuffix = m.role === "assistant" && m.model_used ? ` • ${m.model_used}` : "";
    wrap.appendChild(el("div", "ai-msg-meta", `${m.role === "user" ? "You" : BRAND.ai_name} • ${m.answer_mode}${modelSuffix}`));

    const body = el("div");
    if (m.role === "assistant") {
      renderSafeMarkdown(body, m.content);
    } else {
      body.textContent = m.content;
    }
    wrap.appendChild(body);

    if (m.role === "assistant" && m.cited_pyqs && m.cited_pyqs.length) {
      const cit = el("div", "ai-citations");
      cit.appendChild(el("strong", null, "Referenced Exam Questions:"));
      const ul = el("ul");
      m.cited_pyqs.forEach((q) => {
        const uStr = q.unit !== null && q.unit !== undefined ? ` • Unit ${q.unit}` : "";
        const mStr = q.marks !== null && q.marks !== undefined ? ` • ${q.marks}M` : "";
        ul.appendChild(
          el("li", null, `[${q.subject_code} • ${q.year}${uStr}${mStr}] ${q.question_text}`)
        );
      });
      cit.appendChild(ul);
      wrap.appendChild(cit);
    }
    return wrap;
  }

  async function handleAskAi(e, overridePrompt) {
    if (e) e.preventDefault();
    const input = document.getElementById("ai-prompt-input");
    const prompt = (overridePrompt !== undefined ? overridePrompt : input.value).trim();
    if (prompt.length < 2) {
      showBanner("Please enter a question (at least 2 characters).", "error");
      return;
    }

    const sendBtn = document.getElementById("btn-ai-send");
    sendBtn.disabled = true;
    sendBtn.textContent = "Thinking...";

    try {
      const res = await apiFetch("/api/ai/ask", {
        method: "POST",
        body: JSON.stringify({
          conversation_id: state.activeConversationId,
          prompt: prompt,
          subject_code: document.getElementById("ai-subject-select").value || null,
          mode: document.getElementById("ai-mode-select").value,
        }),
      });
      if (overridePrompt === undefined) input.value = "";
      state.activeConversationId = res.conversation.id;
      await refreshConversationList();
      await loadConversationMessages(res.conversation.id);
    } catch (err) {
      showBanner(err.message, "error");
    } finally {
      sendBtn.disabled = false;
      sendBtn.textContent = "Send";
    }
  }

  // -------------------- 5. Smart Study Calendar --------------------

  async function loadTimetableView() {
    try {
      const [tasksRes, sessRes] = await Promise.all([
        apiFetch("/api/tasks"),
        apiFetch("/api/timetable/sessions"),
      ]);
      state.calTasks = tasksRes.tasks || [];
      state.calSessions = sessRes.sessions || [];
      renderSmartCalendar();
      renderCalendarDayPanel();
    } catch (err) {
      showBanner(err.message, "error");
    }
  }

  function renderSmartCalendar() {
    const grid = document.getElementById("smart-calendar-grid");
    const monthLbl = document.getElementById("cal-month-label");
    if (!grid) return;

    const year = state.calYear;
    const month = state.calMonth;
    const firstDay = new Date(year, month, 1);
    const monthName = firstDay.toLocaleDateString(undefined, { month: "long", year: "numeric" });
    if (monthLbl) monthLbl.textContent = monthName;

    const startOffset = (firstDay.getDay() + 6) % 7; // Mon=0..Sun=6
    const startDate = new Date(year, month, 1 - startOffset);
    const todayStr = _isoFromDate(new Date());

    clearNode(grid);
    for (let i = 0; i < 42; i++) {
      const d = new Date(startDate);
      d.setDate(startDate.getDate() + i);
      const iso = _isoFromDate(d);
      const inMonth = d.getMonth() === month;
      const { dayTasks, daySessions, total } = _itemsForDate(iso, state.calTasks, state.calSessions);

      const cell = el(
        "button",
        `cal-day-cell ${inMonth ? "" : "outside"} ${iso === todayStr ? "today" : ""} ${iso === state.calSelectedDate ? "selected" : ""}`
      );
      cell.type = "button";

      const head = el("div", "cal-day-head");
      head.appendChild(el("span", "cal-day-num tabular", String(d.getDate())));
      if (total > 0) {
        head.appendChild(el("span", "cal-day-badge tabular", String(total)));
      }
      cell.appendChild(head);

      const miniList = el("div", "cal-day-minis");
      dayTasks.slice(0, 2).forEach((t) => {
        miniList.appendChild(el("div", `cal-mini-chip ${t.status === "completed" ? "done" : t.priority}`, t.title));
      });
      if (dayTasks.length < 2 && daySessions.length) {
        daySessions.slice(0, 2 - dayTasks.length).forEach((s) => {
          miniList.appendChild(el("div", `cal-mini-chip ${s.completed ? "done" : "medium"}`, s.topic));
        });
      }
      cell.appendChild(miniList);
      cell.appendChild(_buildDayHoverPopover(dayTasks, daySessions, iso));

      cell.addEventListener("click", () => {
        state.calSelectedDate = iso;
        renderSmartCalendar();
        renderCalendarDayPanel();
      });
      grid.appendChild(cell);
    }
  }

  function renderCalendarDayPanel() {
    const selIso = state.calSelectedDate || _isoFromDate(new Date());
    const todayStr = _isoFromDate(new Date());
    const dateInput = document.getElementById("cal-task-date");
    if (dateInput) dateInput.value = selIso;

    const lbl = document.getElementById("cal-selected-date-label");
    const sub = document.getElementById("cal-selected-date-sub");
    const box = document.getElementById("cal-day-items-list");
    if (!box) return;

    const { dayTasks, daySessions, total } = _itemsForDate(selIso, state.calTasks, state.calSessions);
    if (lbl) lbl.textContent = `${selIso}${selIso === todayStr ? " (Today)" : ""}`;
    if (sub) sub.textContent = `${total} scheduled item(s) on this date`;

    clearNode(box);
    if (!total) {
      box.appendChild(el("div", "empty-state", `No tasks scheduled for ${selIso}. Use the form below to add one.`));
      return;
    }

    dayTasks.forEach((t) => {
      const row = el("div", `task-row ${t.status === "completed" ? "completed" : ""}`);
      const left = el("div", "row-actions");
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = t.status === "completed";
      cb.addEventListener("change", async () => {
        await apiFetch(`/api/tasks/${t.id}`, {
          method: "PUT",
          body: JSON.stringify({ status: cb.checked ? "completed" : "pending" }),
        });
        loadTimetableView();
      });
      left.appendChild(cb);
      const info = el("div");
      info.appendChild(el("div", "task-title-text", t.title));
      info.appendChild(
        el(
          "div",
          "card-subtitle tabular",
          `${t.subject_code || "General"} • ${t.estimated_minutes || 45}m${t.description ? ` • ${t.description}` : ""}`
        )
      );
      left.appendChild(info);
      row.appendChild(left);

      const acts = el("div", "row-actions");
      const pClass = t.priority === "high" ? "badge-red" : t.priority === "medium" ? "badge-amber" : "badge-muted";
      acts.appendChild(el("span", `badge ${pClass}`, t.priority.toUpperCase()));
      const delBtn = el("button", "btn btn-xs btn-outline", "Delete");
      delBtn.addEventListener("click", async () => {
        await apiFetch(`/api/tasks/${t.id}`, { method: "DELETE" });
        loadTimetableView();
      });
      acts.appendChild(delBtn);
      row.appendChild(acts);
      box.appendChild(row);
    });

    daySessions.forEach((s) => {
      box.appendChild(_buildSessionRow(s, () => loadTimetableView()));
    });
  }

  function _subjectTintIndex(code) {
    let sum = 0;
    const str = String(code || "");
    for (let i = 0; i < str.length; i++) sum += str.charCodeAt(i);
    return sum % 5;
  }

  function _buildSessionRow(sess, onChange) {
    const row = el("div", `session-row subj-tint-${_subjectTintIndex(sess.subject_code)} ${sess.completed ? "completed" : ""}`);
    const left = el("div", "row-actions");
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = !!sess.completed;
    cb.addEventListener("change", async () => {
      await apiFetch(`/api/timetable/sessions/${sess.id}`, {
        method: "PUT",
        body: JSON.stringify({ completed: cb.checked }),
      });
      onChange();
    });
    left.appendChild(cb);

    const info = el("div");
    const topLine = el("div", "session-topic-text", `${sess.subject_code}: ${sess.topic}`);
    topLine.style.fontWeight = "600";
    info.appendChild(topLine);
    info.appendChild(
      el("div", "card-subtitle tabular", `${sess.start_time} – ${sess.end_time} (${sess.duration_minutes}m) • ${sess.session_type}`)
    );
    left.appendChild(info);
    row.appendChild(left);

    const acts = el("div", "row-actions");
    const delBtn = el("button", "btn btn-xs btn-outline", "Delete");
    delBtn.addEventListener("click", async () => {
      await apiFetch(`/api/timetable/sessions/${sess.id}`, { method: "DELETE" });
      onChange();
    });
    acts.appendChild(delBtn);
    row.appendChild(acts);
    return row;
  }

  // -------------------- 6. Pomodoro Clock --------------------

  const pomoState = {
    mode: "focus",
    durationSec: 25 * 60,
    remainingSec: 25 * 60,
    running: false,
    intervalId: null,
  };

  function _pomoTodayKey() {
    return "vidyanta_pomo_" + new Date().toISOString().slice(0, 10);
  }

  function _getPomoLog() {
    try {
      return JSON.parse(localStorage.getItem(_pomoTodayKey()) || "[]");
    } catch (_e) {
      return [];
    }
  }

  function _savePomoEntry(entry) {
    const log = _getPomoLog();
    log.unshift(entry);
    localStorage.setItem(_pomoTodayKey(), JSON.stringify(log.slice(0, 30)));
  }

  function _playChime() {
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (!AudioCtx) return;
      const ctx = new AudioCtx();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(880, ctx.currentTime);
      gain.gain.setValueAtTime(0.15, ctx.currentTime);
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.6);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start();
      osc.stop(ctx.currentTime + 0.6);
    } catch (_e) {
      // Ignore audio restrictions
    }
  }

  function _formatMMSS(totalSec) {
    const m = Math.floor(totalSec / 60);
    const s = totalSec % 60;
    return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }

  function _renderPomoDisplay() {
    const timeStr = _formatMMSS(pomoState.remainingSec);
    const disp = document.getElementById("pomo-time-display");
    if (disp) disp.textContent = timeStr;

    const ring = document.getElementById("pomo-progress-ring");
    if (ring) {
      const r = 96;
      const circ = 2 * Math.PI * r;
      ring.style.strokeDasharray = String(circ);
      const frac = pomoState.durationSec > 0 ? pomoState.remainingSec / pomoState.durationSec : 0;
      ring.style.strokeDashoffset = String(circ * (1 - frac));
    }

    const startBtn = document.getElementById("btn-pomo-start");
    const pauseBtn = document.getElementById("btn-pomo-pause");
    if (startBtn && pauseBtn) {
      startBtn.disabled = pomoState.running;
      pauseBtn.disabled = !pomoState.running;
    }

    const pill = document.getElementById("topbar-pomo-pill");
    const pillTime = document.getElementById("topbar-pomo-time");
    if (pill && pillTime) {
      pillTime.textContent = timeStr;
      pill.classList.toggle("hidden", !pomoState.running);
    }
  }

  function _renderPomoStats() {
    const log = _getPomoLog();
    const countEl = document.getElementById("pomo-today-count");
    const minsEl = document.getElementById("pomo-today-mins");
    const listEl = document.getElementById("pomo-log-list");
    if (!countEl || !minsEl || !listEl) return;

    const focusLogs = log.filter((x) => x.mode === "focus");
    countEl.textContent = String(focusLogs.length);
    const totalMins = focusLogs.reduce((acc, x) => acc + (x.minutes || 0), 0);
    minsEl.textContent = `${totalMins}m`;

    clearNode(listEl);
    if (!log.length) {
      listEl.appendChild(el("div", "empty-state", "No completed Pomodoro sessions today yet."));
      return;
    }
    log.forEach((item) => {
      const row = el("div", "history-row");
      const left = el("div");
      left.appendChild(el("div", "profile-name", `${item.subject || "General Study"} • ${item.minutes}m`));
      left.appendChild(el("div", "card-subtitle tabular", `${item.label} • Finished at ${item.time}`));
      row.appendChild(left);
      row.appendChild(el("span", "badge badge-green", "Done"));
      listEl.appendChild(row);
    });
  }

  function setPomodoroMode(mode, minutes) {
    pausePomodoro();
    pomoState.mode = mode;
    pomoState.durationSec = Math.max(1, Number(minutes)) * 60;
    pomoState.remainingSec = pomoState.durationSec;

    const labels = {
      focus: "FOCUS SESSION",
      short: "SHORT BREAK",
      long: "LONG BREAK",
    };
    document.getElementById("pomo-mode-label").textContent = labels[mode] || "FOCUS SESSION";
    document.querySelectorAll("#pomo-mode-tabs .tab-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.pomoMode === mode);
    });
    _renderPomoDisplay();
  }

  function startPomodoro() {
    if (pomoState.running) return;
    pomoState.running = true;
    _renderPomoDisplay();
    pomoState.intervalId = setInterval(() => {
      if (pomoState.remainingSec > 0) {
        pomoState.remainingSec -= 1;
        _renderPomoDisplay();
      } else {
        pausePomodoro();
        _playChime();
        const subjSel = document.getElementById("pomo-subject");
        const subjLabel = subjSel && subjSel.value ? subjSel.value : "General Study";
        const mins = Math.round(pomoState.durationSec / 60);
        const nowStr = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
        _savePomoEntry({
          mode: pomoState.mode,
          label: pomoState.mode === "focus" ? "Focus" : "Break",
          minutes: mins,
          subject: subjLabel,
          time: nowStr,
        });
        _renderPomoStats();
        showBanner(`${pomoState.mode === "focus" ? "Focus session" : "Break"} completed!`, "success");
        pomoState.remainingSec = pomoState.durationSec;
        _renderPomoDisplay();
      }
    }, 1000);
  }

  function pausePomodoro() {
    pomoState.running = false;
    if (pomoState.intervalId) {
      clearInterval(pomoState.intervalId);
      pomoState.intervalId = null;
    }
    _renderPomoDisplay();
  }

  function resetPomodoro() {
    pausePomodoro();
    pomoState.remainingSec = pomoState.durationSec;
    _renderPomoDisplay();
  }

  function loadPomodoroView() {
    _renderPomoDisplay();
    _renderPomoStats();
  }

  // -------------------- 7. To-Do List --------------------

  async function loadTasksView() {
    const params = new URLSearchParams();
    if (state.taskFilterStatus !== "all") params.set("status", state.taskFilterStatus);
    const prio = document.getElementById("task-priority-filter").value;
    if (prio) params.set("priority", prio);

    try {
      const data = await apiFetch(`/api/tasks?${params.toString()}`);
      const badge = document.getElementById("nav-tasks-badge");
      badge.textContent = data.counts.pending;
      badge.classList.toggle("hidden", data.counts.pending === 0);

      const box = document.getElementById("tasks-list-container");
      clearNode(box);
      if (!data.tasks.length) {
        box.appendChild(el("div", "empty-state", "No tasks match your filter."));
        return;
      }
      data.tasks.forEach((t) => {
        const row = el("div", `task-row ${t.status === "completed" ? "completed" : ""}`);
        const left = el("div", "row-actions");
        const cb = document.createElement("input");
        cb.type = "checkbox";
        cb.checked = t.status === "completed";
        cb.addEventListener("change", async () => {
          await apiFetch(`/api/tasks/${t.id}`, {
            method: "PUT",
            body: JSON.stringify({ status: cb.checked ? "completed" : "pending" }),
          });
          loadTasksView();
        });
        left.appendChild(cb);

        const info = el("div");
        info.appendChild(el("div", "task-title-text", t.title));
        const subParts = [t.subject_code || "General", `${t.estimated_minutes}m`];
        if (t.due_date) subParts.push(`Due ${t.due_date}`);
        info.appendChild(el("div", "card-subtitle tabular", subParts.join(" • ")));
        if (t.description) info.appendChild(el("div", "card-subtitle", t.description));
        left.appendChild(info);
        row.appendChild(left);

        const acts = el("div", "row-actions");
        const pClass = t.priority === "high" ? "badge-red" : t.priority === "medium" ? "badge-amber" : "badge-muted";
        acts.appendChild(el("span", `badge ${pClass}`, t.priority.toUpperCase()));

        const editBtn = el("button", "btn btn-xs btn-outline", "Edit");
        editBtn.addEventListener("click", () => {
          document.getElementById("task-edit-id").value = t.id;
          document.getElementById("task-form-title").textContent = "Edit Academic Task";
          document.getElementById("task-title").value = t.title;
          document.getElementById("task-desc").value = t.description || "";
          document.getElementById("task-subject").value = t.subject_code || "";
          document.getElementById("task-priority").value = t.priority;
          document.getElementById("task-due").value = t.due_date || "";
          document.getElementById("task-mins").value = t.estimated_minutes;
          document.getElementById("btn-task-reset").classList.remove("hidden");
        });

        const delBtn = el("button", "btn btn-xs btn-danger-outline", "Del");
        delBtn.addEventListener("click", async () => {
          await apiFetch(`/api/tasks/${t.id}`, { method: "DELETE" });
          loadTasksView();
        });
        acts.appendChild(editBtn);
        acts.appendChild(delBtn);
        row.appendChild(acts);
        box.appendChild(row);
      });
    } catch (err) {
      showBanner(err.message, "error");
    }
  }

  // -------------------- 7. Progress Analytics --------------------

  async function loadAnalyticsView() {
    try {
      const data = await apiFetch("/api/analytics/overview");
      const k = data.kpis;
      document.getElementById("an-logged-hours").textContent = `${k.total_logged_hours}h`;
      document.getElementById("an-planned-hours").textContent = `${k.total_planned_hours}h total planned`;
      document.getElementById("an-practiced-pyqs").textContent = k.practiced_pyqs;
      const b = data.pyq_progress_breakdown;
      document.getElementById("an-pyq-breakdown").textContent =
        `${b.Practiced || 0} Practiced • ${b.Revised || 0} Revised • ${b.Confident || 0} Confident`;

      const taskRate = k.tasks_total ? Math.round((k.tasks_completed / k.tasks_total) * 100) : 0;
      document.getElementById("an-tasks-rate").textContent = `${taskRate}%`;
      document.getElementById("an-tasks-sub").textContent = `${k.tasks_completed} of ${k.tasks_total} tasks completed`;
      document.getElementById("an-mock-papers").textContent = k.generated_papers_count;

      window.ScholaraCharts.renderSubjectReadinessChart(
        document.getElementById("chart-subject-readiness"),
        data.subject_readiness
      );
      window.ScholaraCharts.renderWeeklyStudyChart(
        document.getElementById("chart-weekly-hours"),
        data.weekly_study
      );
      window.ScholaraCharts.renderBreakdownSvg(
        document.getElementById("chart-svg-breakdown"),
        b,
        k
      );
    } catch (err) {
      showBanner(err.message, "error");
    }
  }

  // -------------------- 8. Account & Profile --------------------

  async function loadProfileView() {
    try {
      const data = await apiFetch("/api/profile");
      state.authenticated = Boolean(data.authenticated && data.profile);
      state.guestMode = Boolean(data.guest_mode);
      state.profile = data.profile;
      renderSidebarProfile();

      const authPanel = document.getElementById("auth-panel");
      const profPanel = document.getElementById("profile-panel");
      if ((state.authenticated || state.guestMode) && state.profile) {
        authPanel.classList.add("hidden");
        profPanel.classList.remove("hidden");
        const p = state.profile;
        document.getElementById("prof-name").value = p.display_name || "";
        document.getElementById("prof-email").value = p.email || (state.guestMode ? "Guest" : "");
        document.getElementById("prof-college").value = p.college_name || "";
        document.getElementById("prof-affiliated").value = "AKTU";
        selectManagedCourse("prof-course", "prof-sem", p.course, p.active_semester_id, p.semester);
        document.getElementById("prof-hours").value = p.daily_study_hours || 4;
        document.getElementById("prof-account-name").textContent = p.display_name || "-";
        document.getElementById("prof-account-email").textContent = p.email || (state.guestMode ? "Guest" : "-");
        document.getElementById("prof-account-college").textContent = p.college_name || "Not specified";
        document.getElementById("prof-account-program").textContent =
          `${p.course} • Sem ${p.semester}`;

        // Disable profile/password persistence buttons in Guest Mode
        document.getElementById("profile-form").querySelector("button[type=submit]").disabled = state.guestMode;
        document.getElementById("user-password-form").closest(".card").classList.toggle("hidden", state.guestMode);

        // Personal AI config (or Guest temporary AI config)
        const aiBadge = document.getElementById("prof-ai-badge");
        if (state.guestMode) {
          const limTxt = p.guest_ai_limit ? `${p.guest_ai_used || 0}/${p.guest_ai_limit} used` : "Unlimited";
          aiBadge.textContent = p.ai_key_configured ? "Guest Temp Key" : `Guest (${limTxt})`;
          aiBadge.className = `badge ${p.ai_key_configured ? "badge-green" : "badge-amber"}`;
        } else {
          aiBadge.textContent = p.ai_key_configured ? "Personal Key Active" : "Not Set";
          aiBadge.className = `badge ${p.ai_key_configured ? "badge-green" : "badge-muted"}`;
        }
        document.getElementById("prof-ai-key-status").textContent = p.ai_key_masked || "Not set";
        document.getElementById("prof-ai-model-status").textContent = p.ai_model || "Default";
        const mInp = document.getElementById("prof-ai-model-custom");
        mInp.value = p.ai_model || "";
        const mSel = document.getElementById("prof-ai-model-select");
        if (p.ai_model && Array.from(mSel.options).some((o) => o.value === p.ai_model)) {
          mSel.value = p.ai_model;
        } else {
          mSel.value = "";
        }
      } else {
        authPanel.classList.remove("hidden");
        profPanel.classList.add("hidden");
      }
    } catch (err) {
      showBanner(err.message, "error");
    }
  }

  // -------------------- Event Bindings --------------------

  function bindEvents() {
    [
      ["gate-guest-course", "gate-guest-sem"],
      ["gate-reg-course", "gate-reg-sem"],
      ["reg-course", "reg-sem"],
      ["prof-course", "prof-sem"],
    ].forEach(([courseSelectId, semesterSelectId]) => {
      document.getElementById(courseSelectId).addEventListener("change", (event) => {
        populateCourseSemesters(courseSelectId, semesterSelectId, event.target.value, null, null);
      });
    });

    // Sidebar navigation
    document.querySelectorAll(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => navigateTo(btn.dataset.view));
    });
    document.querySelectorAll("[data-jump]").forEach((btn) => {
      btn.addEventListener("click", () => navigateTo(btn.dataset.jump));
    });
    document.getElementById("btn-topbar-ai").addEventListener("click", () => navigateTo("ai"));
    document.getElementById("global-banner-close").addEventListener("click", hideBanner);

    // Mobile drawer
    document.getElementById("btn-mobile-menu").addEventListener("click", () => {
      document.getElementById("sidebar").classList.toggle("open");
      document.getElementById("sidebar-backdrop").classList.toggle("hidden");
    });
    document.getElementById("sidebar-backdrop").addEventListener("click", () => {
      document.getElementById("sidebar").classList.remove("open");
      document.getElementById("sidebar-backdrop").classList.add("hidden");
    });

    // Theme toggle & accent colors
    document.getElementById("btn-theme-toggle").addEventListener("click", () => {
      const current = document.documentElement.getAttribute("data-theme") || "light";
      applyTheme(current === "dark" ? "light" : "dark");
    });
    document.querySelectorAll("#accent-swatches .swatch").forEach((sw) => {
      sw.addEventListener("click", () => applyAccent(sw.dataset.accent));
    });

    // Pomodoro Clock controls
    document.getElementById("topbar-pomo-pill").addEventListener("click", () => navigateTo("pomodoro"));
    document.querySelectorAll("#pomo-mode-tabs .tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => setPomodoroMode(btn.dataset.pomoMode, btn.dataset.minutes));
    });
    document.getElementById("btn-pomo-start").addEventListener("click", startPomodoro);
    document.getElementById("btn-pomo-pause").addEventListener("click", pausePomodoro);
    document.getElementById("btn-pomo-reset").addEventListener("click", resetPomodoro);
    document.getElementById("btn-pomo-apply-custom").addEventListener("click", () => {
      const mins = Math.max(1, Math.min(120, Number(document.getElementById("pomo-custom-mins").value || 25)));
      setPomodoroMode("focus", mins);
    });
    document.getElementById("btn-pomo-clear-log").addEventListener("click", () => {
      localStorage.removeItem(_pomoTodayKey());
      _renderPomoStats();
    });

    // Dashboard quick ask
    document.getElementById("dash-vidnyra-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const q = document.getElementById("dash-vidnyra-input").value.trim();
      const mode = document.getElementById("dash-vidnyra-mode").value;
      if (q.length < 2) {
        showBanner(`Please enter a question for ${BRAND.ai_name}.`, "error");
        return;
      }
      document.getElementById("dash-vidnyra-input").value = "";
      openAiWithPrompt(q, "", mode);
      await handleAskAi(null, q);
    });

    // Topbar Semester Switcher & Paper Modal
    document.getElementById("topbar-semester-switch").addEventListener("change", async (e) => {
      try {
        const res = await apiFetch("/api/profile/semester", {
          method: "PUT",
          body: JSON.stringify({ semester_id: Number(e.target.value) }),
        });
        document.getElementById("pyq-filter-subject").value = "";
        document.getElementById("pyq-filter-year").value = "";
        document.getElementById("rep-filter-subject").value = "";
        await syncBootstrapData();
        showBanner(res.message, "info");
        navigateTo(state.currentView);
      } catch (err) {
        showBanner(err.message, "error");
      }
    });

    document.getElementById("paper-modal-close").addEventListener("click", () => {
      document.getElementById("paper-modal").classList.add("hidden");
    });

    document.getElementById("btn-pyq-download").addEventListener("click", () => {
      const params = new URLSearchParams({ format: "txt" });
      const subj = document.getElementById("pyq-filter-subject").value;
      const year = document.getElementById("pyq-filter-year").value;
      const unit = document.getElementById("pyq-filter-unit").value;
      const marks = document.getElementById("pyq-filter-marks").value;
      const qtype = document.getElementById("pyq-filter-type").value;
      const search = document.getElementById("pyq-filter-search").value.trim();
      if (subj) params.set("subject_code", subj);
      if (year) params.set("year", year);
      if (unit) params.set("unit", unit);
      if (marks) params.set("marks", marks);
      if (qtype) params.set("question_type", qtype);
      if (search) params.set("search", search);
      window.location.href = `/api/pyqs/export?${params.toString()}`;
    });

    // Gate Auth tabs, login, register, guest
    document.getElementById("gate-banner-close").addEventListener("click", () => {
      document.getElementById("gate-banner").className = "banner hidden";
    });
    document.querySelectorAll("#gate-auth-tabs .tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#gate-auth-tabs .tab-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        const mode = btn.dataset.gateTab;
        document.getElementById("gate-login-form").classList.toggle("hidden", mode !== "login");
        document.getElementById("gate-register-form").classList.toggle("hidden", mode !== "register");
      });
    });

    document.getElementById("gate-login-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await apiFetch("/api/auth/login", {
          method: "POST",
          body: JSON.stringify({
            email: document.getElementById("gate-login-email").value,
            password: document.getElementById("gate-login-password").value,
          }),
        });
        document.getElementById("gate-login-form").reset();
        const ok = await syncBootstrapData();
        if (ok) {
          showBanner(res.message, "success");
          navigateTo("dashboard");
        }
      } catch (err) {
        showGateBanner(err.message, "error");
      }
    });

    document.getElementById("gate-register-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await apiFetch("/api/auth/register", {
          method: "POST",
          body: JSON.stringify({
            display_name: document.getElementById("gate-reg-name").value,
            email: document.getElementById("gate-reg-email").value,
            password: document.getElementById("gate-reg-password").value,
            college_name: document.getElementById("gate-reg-college").value,
            course: document.getElementById("gate-reg-course").value,
            semester_id: Number(document.getElementById("gate-reg-sem").value),
            semester: Number(document.getElementById("gate-reg-sem").selectedOptions[0].dataset.semesterNumber),
          }),
        });
        document.getElementById("gate-register-form").reset();
        const ok = await syncBootstrapData();
        if (ok) {
          showBanner(res.message, "success");
          navigateTo("dashboard");
        }
      } catch (err) {
        showGateBanner(err.message, "error");
      }
    });

    document.getElementById("btn-enter-guest").addEventListener("click", async () => {
      try {
        const courseSelect = document.getElementById("gate-guest-course");
        const semesterSelect = document.getElementById("gate-guest-sem");
        if (!courseSelect.value || !semesterSelect.value) {
          showGateBanner("Select your branch/course and semester before continuing as Guest.", "error");
          return;
        }
        const res = await apiFetch("/api/auth/guest", {
          method: "POST",
          body: JSON.stringify({
            course: courseSelect.value,
            semester_id: Number(semesterSelect.value),
          }),
        });
        const ok = await syncBootstrapData();
        if (ok) {
          showBanner(res.message, "info");
          navigateTo("dashboard");
        }
      } catch (err) {
        showGateBanner(err.message, "error");
      }
    });

    // Auth tabs, login, register, logout inside Profile view
    document.querySelectorAll("#auth-tabs .tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#auth-tabs .tab-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        const mode = btn.dataset.authTab;
        document.getElementById("login-form").classList.toggle("hidden", mode !== "login");
        document.getElementById("register-form").classList.toggle("hidden", mode !== "register");
      });
    });

    document.getElementById("login-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await apiFetch("/api/auth/login", {
          method: "POST",
          body: JSON.stringify({
            email: document.getElementById("login-email").value,
            password: document.getElementById("login-password").value,
          }),
        });
        document.getElementById("login-form").reset();
        showBanner(res.message, "success");
        await syncBootstrapData();
        loadProfileView();
      } catch (err) {
        showBanner(err.message, "error");
      }
    });

    document.getElementById("register-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await apiFetch("/api/auth/register", {
          method: "POST",
          body: JSON.stringify({
            display_name: document.getElementById("reg-name").value,
            email: document.getElementById("reg-email").value,
            password: document.getElementById("reg-password").value,
            college_name: document.getElementById("reg-college").value,
            course: document.getElementById("reg-course").value,
            semester_id: Number(document.getElementById("reg-sem").value),
            semester: Number(document.getElementById("reg-sem").selectedOptions[0].dataset.semesterNumber),
          }),
        });
        document.getElementById("register-form").reset();
        showBanner(res.message, "success");
        await syncBootstrapData();
        loadProfileView();
      } catch (err) {
        showBanner(err.message, "error");
      }
    });

    const performLogout = async () => {
      const res = await apiFetch("/api/auth/logout", { method: "POST" });
      showGateBanner(res.message, "info");
      await syncBootstrapData();
    };
    document.getElementById("btn-prof-logout").addEventListener("click", performLogout);
    document.getElementById("btn-sidebar-auth").addEventListener("click", performLogout);

    // PYQ Explorer tabs & filters
    document.querySelectorAll("#pyq-subtabs .tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => _switchPyqTab(btn.dataset.pyqTab));
    });
    [
      "pyq-filter-subject",
      "pyq-filter-year",
      "pyq-filter-unit",
      "pyq-filter-marks",
      "pyq-filter-type",
      "pyq-toggle-repeated",
      "pyq-toggle-bookmarked",
      "pyq-toggle-group-subject",
      "pyq-toggle-group-year",
    ].forEach((id) => {
      document.getElementById(id).addEventListener("change", fetchAndRenderPyqs);
    });
    let searchTimer = null;
    document.getElementById("pyq-filter-search").addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(fetchAndRenderPyqs, 220);
    });

    document.getElementById("btn-parse-preview").addEventListener("click", handleParsePreview);
    document.getElementById("btn-confirm-import").addEventListener("click", handleConfirmImport);

    // Dashboard Weekly Calendar controls
    document.getElementById("btn-dash-week-prev").addEventListener("click", () => {
      state.dashWeekOffset -= 1;
      loadDashboard();
    });
    document.getElementById("btn-dash-week-next").addEventListener("click", () => {
      state.dashWeekOffset += 1;
      loadDashboard();
    });
    document.getElementById("btn-dash-week-today").addEventListener("click", () => {
      state.dashWeekOffset = 0;
      state.dashSelectedDate = _isoFromDate(new Date());
      loadDashboard();
    });

    // Paper Generator
    document.getElementById("gen-pattern").addEventListener("change", (e) => {
      document.getElementById("gen-custom-box").classList.toggle("hidden", e.target.value !== "custom");
      _updateCustomMarksSummary();
    });
    ["gen-cnt-a", "gen-cnt-b", "gen-cnt-c", "gen-mrk-a", "gen-mrk-b", "gen-mrk-c"].forEach((id) => {
      document.getElementById(id).addEventListener("input", _updateCustomMarksSummary);
    });
    document.getElementById("rep-filter-subject").addEventListener("change", fetchAndRenderRepeated);
    document.getElementById("rep-toggle-only").addEventListener("change", fetchAndRenderRepeated);

    // Syllabus & Units
    document.getElementById("syl-filter-course").addEventListener("change", loadSyllabusView);
    document.getElementById("syl-filter-subject").addEventListener("change", loadSyllabusView);
    document.getElementById("btn-toggle-syl-upload").addEventListener("click", () => {
      document.getElementById("syllabus-upload-panel").classList.toggle("hidden");
    });
    document.getElementById("btn-close-syl-upload").addEventListener("click", () => {
      document.getElementById("syllabus-upload-panel").classList.add("hidden");
    });
    document.getElementById("btn-syl-parse").addEventListener("click", handleParseSyllabus);
    document.getElementById("btn-syl-save").addEventListener("click", handleSaveSyllabus);
    document.getElementById("btn-generate-paper").addEventListener("click", handleGeneratePaper);
    document.getElementById("gen-toggle-citations").addEventListener("change", renderGeneratedPaper);
    document.getElementById("btn-save-paper").addEventListener("click", async () => {
      if (!state.generatedPaper) return;
      try {
        const res = await apiFetch("/api/papers/save", {
          method: "POST",
          body: JSON.stringify({
            title: state.generatedPaper.title,
            subject_code: state.generatedPaper.subject_code,
            total_marks: state.generatedPaper.total_marks,
            question_ids: state.generatedPaper.question_ids,
          }),
        });
        showBanner(res.message, "success");
        loadPaperHistory();
      } catch (err) {
        showBanner(err.message, "error");
      }
    });
    document.getElementById("btn-export-paper-txt").addEventListener("click", async () => {
      if (!state.generatedPaper) return;
      const resp = await fetch("/api/papers/export-txt", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(
          Object.assign({}, state.generatedPaper, {
            include_citations: document.getElementById("gen-toggle-citations").checked,
          })
        ),
      });
      const blob = await resp.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${state.generatedPaper.subject_code}_Mock_Paper.txt`;
      a.click();
      URL.revokeObjectURL(url);
    });
    document.getElementById("btn-print-paper").addEventListener("click", () => window.print());

    // AI Doubt Solver
    document.getElementById("btn-ai-new-chat").addEventListener("click", () => {
      state.activeConversationId = null;
      refreshConversationList();
      renderAiEmptyChat();
    });
    document.getElementById("ai-ask-form").addEventListener("submit", handleAskAi);

    // Smart Study Calendar controls
    document.getElementById("btn-cal-prev").addEventListener("click", () => {
      if (state.calMonth === 0) {
        state.calMonth = 11;
        state.calYear -= 1;
      } else {
        state.calMonth -= 1;
      }
      renderSmartCalendar();
    });
    document.getElementById("btn-cal-next").addEventListener("click", () => {
      if (state.calMonth === 11) {
        state.calMonth = 0;
        state.calYear += 1;
      } else {
        state.calMonth += 1;
      }
      renderSmartCalendar();
    });
    document.getElementById("btn-cal-today").addEventListener("click", () => {
      const now = new Date();
      state.calYear = now.getFullYear();
      state.calMonth = now.getMonth();
      state.calSelectedDate = _isoFromDate(now);
      renderSmartCalendar();
      renderCalendarDayPanel();
    });
    document.getElementById("cal-task-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const dueDate = document.getElementById("cal-task-date").value || state.calSelectedDate;
      try {
        await apiFetch("/api/tasks", {
          method: "POST",
          body: JSON.stringify({
            title: document.getElementById("cal-task-title").value,
            due_date: dueDate,
            subject_code: document.getElementById("cal-task-subject").value || null,
            priority: document.getElementById("cal-task-priority").value,
            estimated_minutes: Number(document.getElementById("cal-task-mins").value || 45),
            description: document.getElementById("cal-task-notes").value,
          }),
        });
        document.getElementById("cal-task-title").value = "";
        document.getElementById("cal-task-notes").value = "";
        state.calSelectedDate = dueDate;
        const dt = new Date(`${dueDate}T00:00:00`);
        state.calYear = dt.getFullYear();
        state.calMonth = dt.getMonth();
        showBanner(`Added task for ${dueDate}.`, "success");
        loadTimetableView();
      } catch (err) {
        showBanner(err.message, "error");
      }
    });

    // Tasks
    document.getElementById("task-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const editId = document.getElementById("task-edit-id").value;
      const payload = {
        title: document.getElementById("task-title").value,
        description: document.getElementById("task-desc").value,
        subject_code: document.getElementById("task-subject").value || null,
        priority: document.getElementById("task-priority").value,
        due_date: document.getElementById("task-due").value || null,
        estimated_minutes: Number(document.getElementById("task-mins").value),
      };
      try {
        if (editId) {
          await apiFetch(`/api/tasks/${editId}`, { method: "PUT", body: JSON.stringify(payload) });
        } else {
          await apiFetch("/api/tasks", { method: "POST", body: JSON.stringify(payload) });
        }
        document.getElementById("task-edit-id").value = "";
        document.getElementById("task-form-title").textContent = "Add Academic Task";
        document.getElementById("btn-task-reset").classList.add("hidden");
        document.getElementById("task-form").reset();
        showBanner("Task saved.", "success");
        loadTasksView();
      } catch (err) {
        showBanner(err.message, "error");
      }
    });

    document.getElementById("btn-task-reset").addEventListener("click", () => {
      document.getElementById("task-edit-id").value = "";
      document.getElementById("task-form-title").textContent = "Add Academic Task";
      document.getElementById("btn-task-reset").classList.add("hidden");
      document.getElementById("task-form").reset();
    });

    document.querySelectorAll("#task-status-tabs .tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.querySelectorAll("#task-status-tabs .tab-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.taskFilterStatus = btn.dataset.taskStatus;
        loadTasksView();
      });
    });
    document.getElementById("task-priority-filter").addEventListener("change", loadTasksView);

    // Profile form
    document.getElementById("profile-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const res = await apiFetch("/api/profile", {
          method: "PUT",
          body: JSON.stringify({
            display_name: document.getElementById("prof-name").value,
            college_name: document.getElementById("prof-college").value,
            course: document.getElementById("prof-course").value,
            semester_id: Number(document.getElementById("prof-sem").value),
            semester: Number(document.getElementById("prof-sem").selectedOptions[0].dataset.semesterNumber),
            daily_study_hours: Number(document.getElementById("prof-hours").value),
          }),
        });
        state.profile = res.profile;
        await syncBootstrapData();
        showBanner(res.message, "success");
      } catch (err) {
        showBanner(err.message, "error");
      }
    });

    // Personal AI settings in Profile
    document.getElementById("prof-ai-model-select").addEventListener("change", (e) => {
      if (e.target.value) {
        document.getElementById("prof-ai-model-custom").value = e.target.value;
      }
    });

    document.getElementById("btn-prof-ai-fetch-models").addEventListener("click", async () => {
      const btn = document.getElementById("btn-prof-ai-fetch-models");
      btn.disabled = true;
      btn.textContent = "Fetching...";
      try {
        const keyVal = document.getElementById("prof-ai-key").value.trim();
        const res = await apiFetch("/api/profile/ai-models", {
          method: "POST",
          body: JSON.stringify(keyVal ? { api_key: keyVal } : {}),
        });
        const sel = document.getElementById("prof-ai-model-select");
        clearNode(sel);
        sel.appendChild(el("option", null, "-- Select a model --")).value = "";
        (res.models || []).forEach((m) => {
          const o = el("option", null, m.id === m.display_name ? m.id : `${m.id} (${m.display_name})`);
          o.value = m.id;
          sel.appendChild(o);
        });
        const cur = document.getElementById("prof-ai-model-custom").value.trim();
        if (cur) sel.value = cur;
        showBanner(`Loaded ${(res.models || []).length} available models from your API key.`, "success");
      } catch (err) {
        showBanner(err.message, "error");
      } finally {
        btn.disabled = false;
        btn.textContent = "Fetch Models";
      }
    });

    document.getElementById("user-ai-config-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const payload = {
          model: document.getElementById("prof-ai-model-custom").value.trim(),
        };
        const keyVal = document.getElementById("prof-ai-key").value.trim();
        if (keyVal) payload.api_key = keyVal;
        const res = await apiFetch("/api/profile/ai-config", {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        document.getElementById("prof-ai-key").value = "";
        showBanner(res.message, "success");
        loadProfileView();
      } catch (err) {
        showBanner(err.message, "error");
      }
    });

    document.getElementById("btn-prof-ai-test").addEventListener("click", async () => {
      const btn = document.getElementById("btn-prof-ai-test");
      btn.disabled = true;
      btn.textContent = "Testing...";
      try {
        const payload = {
          model: document.getElementById("prof-ai-model-custom").value.trim(),
        };
        const keyVal = document.getElementById("prof-ai-key").value.trim();
        if (keyVal) payload.api_key = keyVal;
        const res = await apiFetch("/api/profile/ai-test", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        showBanner(res.message, "success");
      } catch (err) {
        showBanner(err.message, "error");
      } finally {
        btn.disabled = false;
        btn.textContent = "Test Connection";
      }
    });

    document.getElementById("btn-prof-ai-clear").addEventListener("click", async () => {
      try {
        await apiFetch("/api/profile/ai-config", {
          method: "PUT",
          body: JSON.stringify({ clear_key: true }),
        });
        document.getElementById("prof-ai-key").value = "";
        showBanner("Personal API key cleared.", "info");
        loadProfileView();
      } catch (err) {
        showBanner(err.message, "error");
      }
    });

    // User Change Password
    document.getElementById("user-password-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const cur = document.getElementById("prof-pw-current").value;
      const nw = document.getElementById("prof-pw-new").value;
      const cnf = document.getElementById("prof-pw-confirm").value;
      if (nw !== cnf) {
        showBanner("New password and confirmation do not match.", "error");
        return;
      }
      try {
        const res = await apiFetch("/api/profile/password", {
          method: "PUT",
          body: JSON.stringify({ current_password: cur, new_password: nw }),
        });
        document.getElementById("user-password-form").reset();
        showBanner(res.message, "success");
      } catch (err) {
        showBanner(err.message, "error");
      }
    });
  }

  // -------------------- Init --------------------

  document.addEventListener("DOMContentLoaded", async () => {
    applyTheme(localStorage.getItem("scholara_theme") || "light");
    applyAccent(localStorage.getItem("platform_accent") || localStorage.getItem("vidyanta_accent") || "blue");
    try {
      await loadManagedCourses();
    } catch (err) {
      showGateBanner(err.message, "error");
    }
    bindEvents();
    _renderPomoDisplay();
    const ok = await syncBootstrapData();
    if (ok) {
      await loadDashboard();
    }
  });
})();
