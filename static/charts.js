/* Self-hosted HTML5 Canvas & SVG chart renderers for Scholara (100% Offline) */

window.ScholaraCharts = (function () {
  "use strict";

  function _palette() {
    const isDark = document.documentElement.getAttribute("data-theme") === "dark";
    const cssPrimary = getComputedStyle(document.documentElement).getPropertyValue("--primary").trim();
    return {
      textPrimary: isDark ? "#F1F5F9" : "#0F172A",
      textSecondary: isDark ? "#CBD5E1" : "#475569",
      textMuted: isDark ? "#94A3B8" : "#64748B",
      track: isDark ? "#1E293B" : "#F1F5F9",
      grid: isDark ? "#1F2937" : "#E2E8F0",
      planned: isDark ? "#475569" : "#CBD5E1",
      primary: cssPrimary || (isDark ? "#3B82F6" : "#1D4ED8"),
      success: isDark ? "#34D399" : "#047857",
      warning: isDark ? "#FBBF24" : "#D97706",
    };
  }

  function _setupHiDpiCanvas(canvas, logicalW, logicalH) {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = logicalW * dpr;
    canvas.height = logicalH * dpr;
    canvas.style.width = "100%";
    canvas.style.maxWidth = logicalW + "px";
    canvas.style.height = "auto";
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return ctx;
  }

  function renderSubjectReadinessChart(canvas, subjects) {
    if (!canvas) return;
    const W = 520;
    const H = Math.max(210, 48 + subjects.length * 46);
    const ctx = _setupHiDpiCanvas(canvas, W, H);
    ctx.clearRect(0, 0, W, H);

    const pal = _palette();
    if (!subjects || subjects.length === 0) {
      ctx.fillStyle = pal.textMuted;
      ctx.font = "13px -apple-system, BlinkMacSystemFont, sans-serif";
      ctx.fillText("No enrolled subjects yet. Upload a paper or add subjects in Smart Timetable.", 20, 40);
      return;
    }

    const leftPad = 145;
    const rightPad = 56;
    const barW = W - leftPad - rightPad;
    const startY = 22;

    subjects.forEach((subj, idx) => {
      const y = startY + idx * 44;
      const pct = Math.max(0, Math.min(100, Number(subj.preparation_percent || 0)));

      // Label
      ctx.fillStyle = pal.textPrimary;
      ctx.font = "600 12.5px -apple-system, BlinkMacSystemFont, sans-serif";
      ctx.fillText(subj.code, 10, y + 13);

      ctx.fillStyle = pal.textMuted;
      ctx.font = "11px -apple-system, BlinkMacSystemFont, sans-serif";
      const shortName = subj.name.length > 20 ? subj.name.slice(0, 19) + "..." : subj.name;
      ctx.fillText(shortName, 10, y + 28);

      // Track
      ctx.fillStyle = pal.track;
      _roundRect(ctx, leftPad, y + 6, barW, 16, 6);
      ctx.fill();

      // Fill
      const fillW = Math.max(pct > 0 ? 6 : 0, (pct / 100) * barW);
      ctx.fillStyle = pct >= 70 ? pal.success : pct >= 40 ? pal.primary : pal.warning;
      _roundRect(ctx, leftPad, y + 6, fillW, 16, 6);
      ctx.fill();

      // Value
      ctx.fillStyle = pal.textPrimary;
      ctx.font = "600 12px ui-monospace, monospace";
      ctx.fillText(pct + "%", leftPad + barW + 10, y + 18);
    });
  }

  function renderWeeklyStudyChart(canvas, weekly) {
    if (!canvas) return;
    const W = 520;
    const H = 250;
    const ctx = _setupHiDpiCanvas(canvas, W, H);
    ctx.clearRect(0, 0, W, H);

    const pal = _palette();
    if (!weekly || weekly.length === 0) {
      ctx.fillStyle = pal.textMuted;
      ctx.font = "13px -apple-system, BlinkMacSystemFont, sans-serif";
      ctx.fillText("No study activity recorded yet.", 20, 40);
      return;
    }

    const padLeft = 42;
    const padRight = 18;
    const padTop = 34;
    const padBottom = 38;
    const plotW = W - padLeft - padRight;
    const plotH = H - padTop - padBottom;

    const maxVal = Math.max(
      2,
      ...weekly.map((d) => Math.max(d.logged_hours || 0, d.planned_hours || 0))
    );
    const yMax = Math.ceil(maxVal);

    // Legend
    ctx.fillStyle = pal.planned;
    ctx.fillRect(padLeft, 10, 12, 10);
    ctx.fillStyle = pal.textSecondary;
    ctx.font = "11.5px -apple-system, BlinkMacSystemFont, sans-serif";
    ctx.fillText("Planned (hrs)", padLeft + 16, 19);

    ctx.fillStyle = pal.primary;
    ctx.fillRect(padLeft + 110, 10, 12, 10);
    ctx.fillStyle = pal.textSecondary;
    ctx.fillText("Logged (hrs)", padLeft + 126, 19);

    // Horizontal grid lines
    ctx.strokeStyle = pal.grid;
    ctx.lineWidth = 1;
    const steps = 4;
    for (let i = 0; i <= steps; i++) {
      const y = padTop + (plotH * i) / steps;
      ctx.beginPath();
      ctx.moveTo(padLeft, y);
      ctx.lineTo(W - padRight, y);
      ctx.stroke();

      const labelVal = (yMax * (steps - i)) / steps;
      ctx.fillStyle = pal.textMuted;
      ctx.font = "11px ui-monospace, monospace";
      ctx.fillText(labelVal.toFixed(1), 6, y + 4);
    }

    const groupW = plotW / weekly.length;
    const barW = Math.min(18, groupW * 0.28);

    weekly.forEach((d, idx) => {
      const cx = padLeft + idx * groupW + groupW / 2;
      const plannedH = ((d.planned_hours || 0) / yMax) * plotH;
      const loggedH = ((d.logged_hours || 0) / yMax) * plotH;

      // Planned bar
      ctx.fillStyle = pal.planned;
      _roundRect(ctx, cx - barW - 2, padTop + plotH - plannedH, barW, plannedH, 3);
      ctx.fill();

      // Logged bar
      ctx.fillStyle = pal.primary;
      _roundRect(ctx, cx + 2, padTop + plotH - loggedH, barW, loggedH, 3);
      ctx.fill();

      // Day label
      ctx.fillStyle = pal.textSecondary;
      ctx.font = "11.5px -apple-system, BlinkMacSystemFont, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(d.label, cx, H - 14);
      ctx.textAlign = "left";
    });
  }

  function renderBreakdownSvg(container, pyqBreakdown, kpis) {
    if (!container) return;
    container.textContent = "";

    const totalPyqs = Math.max(1, kpis.total_pyqs || 0);
    const practicedTotal = kpis.practiced_pyqs || 0;
    const pyqPct = Math.round((practicedTotal / totalPyqs) * 100);

    const totalTasks = Math.max(1, kpis.tasks_total || 0);
    const completedTasks = kpis.tasks_completed || 0;
    const taskPct = kpis.tasks_total ? Math.round((completedTasks / totalTasks) * 100) : 0;

    container.appendChild(
      _buildRingCard(
        "PYQ Mastery",
        pyqPct,
        "#1D4ED8",
        `${practicedTotal} of ${kpis.total_pyqs || 0} practiced`,
        `Practiced: ${pyqBreakdown.Practiced || 0} • Revised: ${pyqBreakdown.Revised || 0} • Confident: ${pyqBreakdown.Confident || 0}`
      )
    );

    container.appendChild(
      _buildRingCard(
        "Task Completion",
        taskPct,
        "#047857",
        `${completedTasks} of ${kpis.tasks_total || 0} done`,
        `${kpis.tasks_pending || 0} pending tasks remaining`
      )
    );
  }

  function _buildRingCard(title, pct, color, primaryLine, secondaryLine) {
    const pal = _palette();
    const card = document.createElement("div");
    card.className = "svg-ring-card";

    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("width", "76");
    svg.setAttribute("height", "76");
    svg.setAttribute("viewBox", "0 0 76 76");

    const r = 30;
    const circ = 2 * Math.PI * r;
    const offset = circ * (1 - Math.max(0, Math.min(100, pct)) / 100);

    const bgCircle = document.createElementNS(ns, "circle");
    bgCircle.setAttribute("cx", "38");
    bgCircle.setAttribute("cy", "38");
    bgCircle.setAttribute("r", String(r));
    bgCircle.setAttribute("fill", "none");
    bgCircle.setAttribute("stroke", pal.grid);
    bgCircle.setAttribute("stroke-width", "7");

    const fgCircle = document.createElementNS(ns, "circle");
    fgCircle.setAttribute("cx", "38");
    fgCircle.setAttribute("cy", "38");
    fgCircle.setAttribute("r", String(r));
    fgCircle.setAttribute("fill", "none");
    fgCircle.setAttribute("stroke", color);
    fgCircle.setAttribute("stroke-width", "7");
    fgCircle.setAttribute("stroke-linecap", "round");
    fgCircle.setAttribute("stroke-dasharray", String(circ));
    fgCircle.setAttribute("stroke-dashoffset", String(offset));
    fgCircle.setAttribute("transform", "rotate(-90 38 38)");

    const text = document.createElementNS(ns, "text");
    text.setAttribute("x", "38");
    text.setAttribute("y", "42");
    text.setAttribute("text-anchor", "middle");
    text.setAttribute("font-size", "13");
    text.setAttribute("font-weight", "700");
    text.setAttribute("font-family", "ui-monospace, monospace");
    text.setAttribute("fill", pal.textPrimary);
    text.textContent = pct + "%";

    svg.appendChild(bgCircle);
    svg.appendChild(fgCircle);
    svg.appendChild(text);

    const info = document.createElement("div");
    const h = document.createElement("div");
    h.style.fontWeight = "600";
    h.style.fontSize = "13.5px";
    h.style.color = pal.textPrimary;
    h.textContent = title;

    const p1 = document.createElement("div");
    p1.style.fontSize = "12.5px";
    p1.style.color = pal.textSecondary;
    p1.textContent = primaryLine;

    const p2 = document.createElement("div");
    p2.style.fontSize = "11.5px";
    p2.style.color = pal.textMuted;
    p2.textContent = secondaryLine;

    info.appendChild(h);
    info.appendChild(p1);
    info.appendChild(p2);

    card.appendChild(svg);
    card.appendChild(info);
    return card;
  }

  function _roundRect(ctx, x, y, w, h, r) {
    if (w <= 0 || h <= 0) {
      ctx.beginPath();
      return;
    }
    const radius = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + radius, y);
    ctx.arcTo(x + w, y, x + w, y + h, radius);
    ctx.arcTo(x + w, y + h, x, y + h, radius);
    ctx.arcTo(x, y + h, x, y, radius);
    ctx.arcTo(x, y, x + w, y, radius);
    ctx.closePath();
  }

  return {
    renderSubjectReadinessChart,
    renderWeeklyStudyChart,
    renderBreakdownSvg,
  };
})();
