const groupedAmount = /^\d{1,3}([,. ])\d{3}(?:\1\d{3})*$/;
const smallNumbers = [
  "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
  "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen",
  "eighteen", "nineteen",
];
const tens = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"];
const scales = ["", "thousand", "million", "billion", "trillion", "quadrillion", "quintillion", "sextillion"];
const wordForms = {
  en: { numbers: smallNumbers, ranks: scales, point: "point" },
  da: {
    numbers: "nul en to tre fire fem seks syv otte ni ti elleve tolv tretten fjorten femten seksten sytten atten nitten".split(" "),
    ranks: ["", "tusind", "million", "milliard", "billion", "billiard", "trillion", "trilliard"],
    point: "komma",
  },
  vi: {
    numbers: "không một hai ba bốn năm sáu bảy tám chín".split(" "),
    ranks: ["", "nghìn", "triệu", "tỷ", "nghìn tỷ", "triệu tỷ", "tỷ tỷ", "nghìn tỷ tỷ"],
    point: "phẩy",
  },
  fr: {
    numbers: "zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize dix-sept dix-huit dix-neuf".split(" "),
    ranks: ["", "mille", "million", "milliard", "billion", "billiard", "trillion", "trilliard"],
    point: "virgule",
  },
  de: {
    numbers: "null eins zwei drei vier fünf sechs sieben acht neun zehn elf zwölf dreizehn vierzehn fünfzehn sechzehn siebzehn achtzehn neunzehn".split(" "),
    ranks: ["", "tausend", "Million", "Milliarde", "Billion", "Billiarde", "Trillion", "Trilliarde"],
    point: "Komma",
  },
};
const danishTens = ["", "", "tyve", "tredive", "fyrre", "halvtreds", "tres", "halvfjerds", "firs", "halvfems"];
const frenchTens = ["", "", "vingt", "trente", "quarante", "cinquante", "soixante"];
const germanTens = ["", "", "zwanzig", "dreißig", "vierzig", "fünfzig", "sechzig", "siebzig", "achtzig", "neunzig"];

function currencyDetails(option) {
  return { code: option.value, ...option.dataset, places: Number(option.dataset.places) };
}

function amountParts(value, currency, { editing = false, looseGrouping = false } = {}) {
  const text = value.trim().replace(/[\u00a0\u202f]/g, " ");
  const [whole, fraction, ...extra] = currency.places ? text.split(currency.decimal) : [text];
  if (extra.length || (fraction !== undefined &&
      (!/^\d*$/.test(fraction) || fraction.length > currency.places || (!editing && !fraction)))) {
    return null;
  }
  const grouping = groupedAmount.exec(whole)?.[1];
  let digits = whole;
  if (grouping && (!currency.places || grouping === currency.grouping || grouping === " ")) {
    digits = whole.replaceAll(grouping, "");
  } else if (looseGrouping) {
    digits = whole.replaceAll(currency.grouping, "");
  }
  if (!digits && fraction !== undefined) digits = "0";
  return /^\d+$/.test(digits) ? { digits, fraction } : null;
}

function formatAmount({ digits, fraction }, currency) {
  const grouped = digits.replace(/\B(?=(\d{3})+(?!\d))/g, currency.grouping);
  return fraction === undefined ? grouped : grouped + currency.decimal + fraction;
}

function wordsBelowThousand(value) {
  const hundreds = Math.floor(value / 100);
  const remainder = value % 100;
  const words = [];
  if (hundreds) words.push(smallNumbers[hundreds] + " hundred");
  if (remainder && remainder < 20) {
    words.push(smallNumbers[remainder]);
  } else if (remainder >= 20) {
    const units = remainder % 10;
    words.push(tens[Math.floor(remainder / 10)] + (units ? "-" + smallNumbers[units] : ""));
  }
  return words.join(" ");
}

function localizedGroup(value, language, scale, followsHigherGroup) {
  if (language === "en") return wordsBelowThousand(value);
  const numbers = wordForms[language].numbers;
  const hundred = Math.floor(value / 100);
  const rest = value % 100;
  const units = rest % 10;
  const ten = Math.floor(rest / 10);
  if (language === "de") {
    const prefix = hundred ? (hundred === 1 ? "ein" : numbers[hundred]) + "hundert" : "";
    if (!rest) return prefix;
    if (rest === 1 && scale) return prefix + (scale === 1 ? "ein" : "eine");
    if (rest < 20) return prefix + numbers[rest];
    return prefix + (units ? (units === 1 ? "ein" : numbers[units]) + "und" : "") + germanTens[ten];
  }
  if (language === "da") {
    const prefix = hundred ? (hundred === 1 ? "et" : numbers[hundred]) + " hundrede" : "";
    const suffix = rest < 20 ? numbers[rest] : (units ? numbers[units] + "og" : "") + danishTens[ten];
    return prefix && rest ? prefix + " og " + suffix : prefix || suffix;
  }
  if (language === "vi") {
    const prefix = hundred || followsHigherGroup ? numbers[hundred] + " trăm" : "";
    const middle = ten > 1 ? numbers[ten] + " mươi" : ten === 1 ? "mười" : prefix && units ? "lẻ" : "";
    const last = units === 1 && ten > 1 ? "mốt" : units === 5 && ten ? "lăm" : units ? numbers[units] : "";
    return [prefix, middle, last].filter(Boolean).join(" ");
  }
  const prefix = hundred ? (hundred === 1 ? "cent" : numbers[hundred] + " cent" + (!rest && scale !== 1 ? "s" : "")) : "";
  let suffix = "";
  if (rest < 20) {
    suffix = rest ? numbers[rest] : "";
  } else if (rest < 70) {
    suffix = frenchTens[ten] + (units === 1 ? " et un" : units ? "-" + numbers[units] : "");
  } else if (rest < 80) {
    suffix = "soixante" + (rest === 71 ? " et " : "-") + numbers[rest - 60];
  } else {
    suffix = "quatre-vingt" + (rest > 80 ? "-" + numbers[rest - 80] : scale === 1 ? "" : "s");
  }
  return [prefix, suffix].filter(Boolean).join(" ");
}

function amountInWords({ digits, fraction }, language) {
  const form = wordForms[language];
  const groups = digits.match(/\d{1,3}(?=(?:\d{3})*$)/g);
  const words = [];
  for (const [index, group] of groups.entries()) {
    const value = Number(group);
    if (!value) continue;
    const scale = groups.length - index - 1;
    if (language === "da" && value === 1 && scale === 1) {
      words.push("et");
    } else if (!(language === "fr" && value === 1 && scale === 1)) {
      words.push(localizedGroup(value, language, scale, words.length > 0));
    }
    if (scale) {
      let rank = form.ranks[scale];
      if (value > 1 && scale > 1 && language === "fr") rank += "s";
      if (value > 1 && scale > 1 && language === "da") rank += "er";
      if (value > 1 && scale > 1 && language === "de") rank += rank.endsWith("e") ? "n" : "en";
      if (scale === 1 && language === "de") words[words.length - 1] += rank;
      else words.push(rank);
    }
  }
  if (!words.length) words.push(form.numbers[0]);
  const decimals = (fraction ?? "").replace(/0+$/, "");
  if (decimals) words.push(form.point, ...Array.from(decimals, digit => form.numbers[Number(digit)]));
  const joined = words.join(" ");
  const result = language === "de" ? joined.replace(/tausend (?=[a-zäöüß])/gi, "tausend") : joined;
  return result[0].toUpperCase() + result.slice(1);
}

function formatAmountField(field, currency, parts) {
  if (!parts) return;
  const raw = field.value;
  const caret = field.selectionStart ?? raw.length;
  const isEditable = char => /\d/.test(char) || (currency.places && char === currency.decimal);
  const beforeCaret = Array.from(raw.slice(0, caret)).filter(isEditable).length;
  const formatted = formatAmount(parts, currency);
  if (formatted === raw) return;

  let position = 0;
  let characters = 0;
  while (characters < beforeCaret && position < formatted.length) {
    if (isEditable(formatted[position++])) characters++;
  }
  if (parts.fraction !== undefined && raw.startsWith(currency.decimal) && caret > 0) {
    position = Math.min(position + 1, formatted.length);
  }
  field.value = formatted;
  field.setSelectionRange(position, position);
}

function mountAmountField(field, currencySelection, signal) {
  let wasValid = true;
  field.addEventListener("beforeinput", event => {
    if (event.isComposing) return;
    const currency = currencyDetails(currencySelection.selectedOptions[0]);
    wasValid = field.value === "" || amountParts(field.value, currency, { editing: true }) !== null;
    // Keep backspace and delete moving past automatically inserted grouping separators.
    const start = field.selectionStart;
    if (!event.cancelable || !wasValid || start !== field.selectionEnd) return;
    const backwards = event.inputType === "deleteContentBackward";
    const forwards = event.inputType === "deleteContentForward";
    if (backwards && field.value[start - 1] === currency.grouping) {
      event.preventDefault();
      field.setRangeText("", start - 2, start, "start");
    } else if (forwards && field.value[start] === currency.grouping) {
      event.preventDefault();
      field.setRangeText("", start, start + 2, "start");
    } else {
      return;
    }
    formatAmountField(field, currency, amountParts(field.value, currency, { editing: true, looseGrouping: true }));
    field.dispatchEvent(new Event("input", { bubbles: true }));
  }, { signal });

  field.addEventListener("input", event => {
    if (event.isComposing) return;
    const currency = currencyDetails(currencySelection.selectedOptions[0]);
    const typedDigits = event.inputType === "insertText" && /^\d+$/.test(event.data ?? "");
    const typedOrDeleted = typedDigits || event.inputType?.startsWith("delete");
    const editing = event.inputType === "insertText" && event.data === currency.decimal;
    const parts = amountParts(field.value, currency, { editing: editing || typedOrDeleted, looseGrouping: wasValid && typedOrDeleted });
    formatAmountField(field, currency, parts);
  }, { signal });
}

function mountCurrency(root, selection, fields, resultCurrency, language, t, signal) {
  const help = root.querySelectorAll("#initial-help, #goal_amount-help");
  const note = root.querySelector("#currency-note");
  const units = root.querySelectorAll("[data-currency-unit]");
  const readouts = fields.map(field => root.querySelector("#" + field.id + "-words"));
  let previous = currencyDetails(selection.selectedOptions[0]);

  function updateWords(field, index) {
    const parts = amountParts(field.value, previous);
    readouts[index].textContent = parts ? amountInWords(parts, language) : "";
  }

  function updateNote(currency) {
    const fractionalVnd = !currency.places && fields.some(field => {
      if (field.closest("[hidden]")) return false;
      if (amountParts(field.value, currency)) return false;
      const fraction = amountParts(field.value, { ...currency, places: 2 })?.fraction ?? "";
      return /[1-9]/.test(fraction);
    });
    if (fractionalVnd) {
      note.textContent = t("whole_vnd");
    } else if (resultCurrency && resultCurrency !== currency.code) {
      note.textContent = t("update_currency", { code: currency.code });
    } else {
      note.textContent = "";
    }
  }

  selection.addEventListener("change", () => {
    const currency = currencyDetails(selection.selectedOptions[0]);
    for (const field of fields) {
      let parts = amountParts(field.value, previous, { editing: true });
      if (!parts && !previous.places) {
        parts = amountParts(field.value, { ...previous, places: 2 });
      }
      if (parts) {
        if (!parts.fraction || (!currency.places && !/[1-9]/.test(parts.fraction))) parts.fraction = undefined;
        field.value = formatAmount(parts, currency);
      }
      field.inputMode = currency.places ? "decimal" : "numeric";
    }
    for (const unit of units) unit.textContent = currency.code;
    for (const hint of help) hint.textContent = t("amount_help", { code: currency.code, example: currency.example });
    previous = currency;
    fields.forEach(updateWords);
    updateNote(currency);
  }, { signal });
  fields.forEach((field, index) => {
    updateWords(field, index);
    field.addEventListener("input", () => {
      updateWords(field, index);
      updateNote(previous);
    }, { signal });
  });
  root.querySelector("#monthly-toggle").addEventListener("change", () => updateNote(previous), { signal });
  updateNote(previous);
}

function mountGrowthChart(container, currency, t, signal) {
  const canvas = container.querySelector("canvas");
  const context = canvas.getContext("2d");
  if (!context) return;

  const checkpoints = JSON.parse(container.querySelector(".growth-data").textContent);
  const last = checkpoints.length - 1;
  const duration = checkpoints[last].days;
  const slider = container.querySelector("input[type=range]");
  const selectedDate = container.querySelector(".selected-date");
  const values = container.querySelectorAll("dd");
  const printed = new Intl.NumberFormat(currency.locale, { maximumFractionDigits: currency.places });
  const scale = container.querySelector(".chart-scale");
  const totalLegend = container.querySelector("[data-total-legend]");
  const interestLegend = container.querySelector("[data-interest-legend]");
  const palette = getComputedStyle(container);
  const color = name => palette.getPropertyValue(name).trim();
  const muted = color("--muted");
  const grid = color("--edge");
  const guide = color("--chart-guide");
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  let viewAnimation;

  function makeView(series) {
    const maximum = Number(checkpoints[last][series[0].key]);
    const targetStep = Math.max(10 ** -currency.places, maximum / 4);
    const magnitude = 10 ** Math.floor(Math.log10(targetStep));
    const step = [1, 2, 5, 10].find(value => value * magnitude >= targetStep) * magnitude;
    const ticks = Math.max(1, Math.ceil(maximum / step));
    const max = ticks * step;
    const unit = max >= 1e10 ? 10 ** (Math.floor(Math.log10(step) / 3) * 3) : 1;
    const labels = Array.from({ length: ticks + 1 }, (_, index) => printed.format(index * step / unit));
    return { series, step, max, unit, labels };
  }

  const views = {
    total: makeView([
      { key: "balance", color: color("--chart-balance"), dash: [] },
      { key: "deposited", color: color("--chart-deposit"), dash: [5, 5] },
    ]),
    interest: makeView([{ key: "interest", color: color("--chart-interest"), dash: [] }]),
  };
  let view = views.total;

  let selected = last;
  let left;
  let plotWidth;

  function draw() {
    const width = canvas.clientWidth;
    const height = canvas.clientHeight;
    if (!width || !height) return;
    const ratio = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * ratio);
    canvas.height = Math.round(height * ratio);
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.font = '11px "Segoe UI", sans-serif';
    left = Math.ceil(Math.max(...view.labels.map(label => context.measureText(label).width))) + 12;
    plotWidth = Math.max(1, width - left - 22);
    const top = 10;
    const bottom = height - 24;
    const x = index => left + checkpoints[index].days * plotWidth / Math.max(1, duration);
    const y = value => bottom - value / view.max * (bottom - top);

    context.fillStyle = muted;
    context.textBaseline = "middle";
    context.textAlign = "right";
    for (const [index, label] of view.labels.entries()) {
      const lineY = y(view.step * index);
      context.fillText(label, left - 8, lineY);
      context.beginPath();
      context.strokeStyle = grid;
      context.moveTo(left, lineY);
      context.lineTo(left + plotWidth, lineY);
      context.stroke();
    }

    context.textAlign = "left";
    context.fillText(checkpoints[0].label, x(0), bottom + 15);
    if (last > 0) {
      context.textAlign = "right";
      context.fillText(checkpoints[last].label, x(last), bottom + 15);
      const middle = checkpoints.findIndex(point => point.days >= duration / 2);
      const middleLabel = checkpoints[middle].label;
      const half = context.measureText(middleLabel).width / 2;
      const startEdge = left + context.measureText(checkpoints[0].label).width;
      const endEdge = x(last) - context.measureText(checkpoints[last].label).width;
      if (x(middle) - half > startEdge + 12 && x(middle) + half < endEdge - 12) {
        context.textAlign = "center";
        context.fillText(middleLabel, x(middle), bottom + 15);
      }
    }

    context.beginPath();
    context.strokeStyle = guide;
    context.setLineDash([3, 4]);
    context.moveTo(x(selected), top);
    context.lineTo(x(selected), bottom);
    context.stroke();

    for (const { key, color, dash } of view.series) {
      context.beginPath();
      context.lineWidth = 2.5;
      context.lineJoin = "round";
      context.strokeStyle = color;
      context.setLineDash(dash);
      context.moveTo(x(0), y(Number(checkpoints[0][key])));
      for (let index = 1; index <= last; index++) {
        context.lineTo(x(index), y(Number(checkpoints[index][key])));
      }
      context.stroke();
      context.beginPath();
      context.fillStyle = color;
      context.arc(x(selected), y(Number(checkpoints[selected][key])), dash.length ? 3.5 : 5, 0, 2 * Math.PI);
      context.fill();
    }
  }

  function selectDate(index) {
    if (index === selected) return;
    selected = index;
    const point = checkpoints[selected];
    slider.value = selected;
    slider.style.setProperty("--range-progress", (selected / last * 100) + "%");
    selectedDate.textContent = point.label;
    slider.setAttribute("aria-valuetext", point.label);
    for (const [index, value] of point.amounts.entries()) {
      values[index].textContent = value;
    }
    draw();
  }

  function showView(name, animate = false) {
    view = views[name];
    totalLegend.hidden = name !== "total";
    interestLegend.hidden = name !== "interest";
    scale.textContent = view.unit === 1 ? currency.code : t("axis_unit", { amount: printed.format(view.unit), code: currency.code });
    draw();
    if (animate && !reducedMotion.matches && typeof canvas.animate === "function") {
      viewAnimation?.cancel();
      viewAnimation = canvas.animate(
        [{ opacity: 0.55, transform: "translateY(3px)" }, { opacity: 1, transform: "translateY(0)" }],
        { duration: 180, easing: "ease-out" },
      );
    }
  }

  for (const radio of container.querySelectorAll('[name="chart-view"]')) {
    radio.addEventListener("change", () => showView(radio.value, true), { signal });
  }
  slider.addEventListener("input", () => selectDate(Number(slider.value)), { signal });
  canvas.addEventListener("pointerdown", event => {
    if (!plotWidth) return;
    const day = (event.clientX - canvas.getBoundingClientRect().left - left) * duration / plotWidth;
    const nearest = checkpoints.reduce((best, point, index) =>
      Math.abs(point.days - day) < Math.abs(checkpoints[best].days - day) ? index : best, 0);
    selectDate(nearest);
  }, { signal });

  container.hidden = false;
  slider.style.setProperty("--range-progress", last ? "100%" : "0%");
  showView("total");
  const resize = new ResizeObserver(draw);
  resize.observe(canvas);
  signal.addEventListener("abort", () => {
    resize.disconnect();
    viewAnimation?.cancel();
  }, { once: true });
}

function addCalendarMonths(isoDate, months) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(isoDate)) return null;
  const [year, month, day] = isoDate.split("-").map(Number);
  const end = new Date(0);
  end.setUTCFullYear(year, month + months, 0);
  if (end.getUTCFullYear() > 9999) return null;
  end.setUTCDate(Math.min(day, end.getUTCDate()));
  return end;
}

function mountSavingsPeriod(root, onWithdrawalChange, signal) {
  const period = root.querySelector("#savings-period");
  const deposit = root.querySelector("#deposit_date");
  const withdrawal = root.querySelector("#withdrawal_date");
  const withdrawalToggle = root.querySelector("#withdrawal-toggle");
  const maturity = root.querySelector("#maturity_date");
  const length = root.querySelector("#term_length");
  const unit = root.querySelector("#term_unit");

  function updatePeriod() {
    const count = length.value.trim();
    const { months, max } = unit.selectedOptions[0].dataset;
    const valid = /^\d+$/.test(count) && Number(count) >= 1 && Number(count) <= Number(max);
    const end = valid ? addCalendarMonths(deposit.value, Number(count) * Number(months)) : null;
    maturity.value = end?.toISOString().slice(0, 10) ?? "";
    onWithdrawalChange((withdrawalToggle.checked ? withdrawal.value : "") || maturity.value);
  }

  period.addEventListener("input", updatePeriod, { signal });
  updatePeriod();
}

function mountOptionalFields(root, signal) {
  for (const toggle of root.querySelectorAll(".optional-toggle [role='switch']")) {
    const field = root.querySelector("#" + toggle.getAttribute("aria-controls"));
    const input = field.querySelector("input");
    function update() {
      field.hidden = !toggle.checked;
      input.disabled = !toggle.checked;
    }
    toggle.addEventListener("change", update, { signal });
    update();
  }
}

function mountInterestOptions(root, t, signal) {
  const deposit = root.querySelector("#deposit_date");
  const maturity = root.querySelector("#maturity_date");
  const preview = root.querySelector("#rate-preview");
  const fixedField = root.querySelector("#fixed-rate-field");
  const nonTermField = root.querySelector("#non-term-rate-field");
  const payout = root.querySelector("#payout");
  const method = root.querySelector("#interest-method");
  const payoutHelp = root.querySelector("#payout-help");

  function updateRates(withdrawal) {
    const valid = deposit.value && withdrawal && withdrawal >= deposit.value &&
      (!maturity.value || maturity.value > deposit.value);
    const fixedApplies = Boolean(maturity.value && withdrawal >= maturity.value);
    const nonTermApplies = !fixedApplies || withdrawal !== maturity.value;
    fixedField.hidden = Boolean(valid && !fixedApplies);
    nonTermField.hidden = Boolean(valid && !nonTermApplies);
    preview.hidden = !valid;
    if (!maturity.value) {
      preview.textContent = t("no_maturity");
    } else if (!fixedApplies) {
      preview.textContent = t("early");
    } else if (!nonTermApplies) {
      preview.textContent = t("at_maturity");
    } else {
      preview.textContent = t("after_maturity");
    }
  }

  function updatePayout() {
    const value = payout.querySelector("input:checked").value;
    method.hidden = value !== "end";
    payoutHelp.textContent = t("payout_" + value + "_help");
  }

  mountSavingsPeriod(root, updateRates, signal);
  payout.addEventListener("change", updatePayout, { signal });
  updatePayout();
}

function mountGoose(root, signal) {
  const goose = root.querySelector(".goose");
  const toggle = root.querySelector("#goose-toggle");
  const summary = root.querySelector(".results .balance, .results .empty");
  const track = document.createElement("div");
  track.className = "goose-track";
  track.setAttribute("aria-hidden", "true");
  summary.append(track);
  track.append(goose);
  goose.hidden = false;
  const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  let walk;
  try {
    toggle.checked = localStorage.getItem("interestapp-goose") !== "off";
  } catch {}
  toggle.closest("label").hidden = false;

  function position(point) {
    return "translate(" + point.x + "px, " + point.y + "px)";
  }

  function startPatrol() {
    walk?.cancel();
    track.hidden = !toggle.checked;
    if (track.hidden) return;
    const left = 3;
    const top = 3;
    const right = Math.max(left, track.clientWidth - goose.offsetWidth - 3);
    const bottom = Math.max(top, track.clientHeight - goose.offsetHeight - 3);
    const corners = [
      { x: right, y: bottom, facing: "left" },
      { x: left, y: bottom, facing: "right" },
      { x: left, y: top, facing: "right" },
      { x: right, y: top, facing: "left" },
    ];
    goose.dataset.facing = corners[0].facing;
    goose.style.transform = position(corners[0]);
    if (reducedMotion.matches || typeof goose.animate !== "function") return;

    function walkToNextCorner(index) {
      const from = corners[index];
      const next = (index + 1) % corners.length;
      const to = corners[next];
      goose.dataset.facing = from.facing;
      const duration = Math.max(400, Math.hypot(to.x - from.x, to.y - from.y) * 11);
      const leg = goose.animate(
        [{ transform: position(from) }, { transform: position(to) }],
        { duration, fill: "forwards", easing: "linear" },
      );
      walk = leg;
      leg.finished.then(() => {
        if (signal.aborted || walk !== leg) return;
        goose.style.transform = position(to);
        leg.cancel();
        walkToNextCorner(next);
      }, () => {});
    }

    walkToNextCorner(0);
  }

  const resize = new ResizeObserver(startPatrol);
  resize.observe(track);
  reducedMotion.addEventListener("change", startPatrol, { signal });
  toggle.addEventListener("change", () => {
    try {
      localStorage.setItem("interestapp-goose", toggle.checked ? "on" : "off");
    } catch {}
    startPatrol();
  }, { signal });
  signal.addEventListener("abort", () => {
    resize.disconnect();
    walk?.cancel();
  }, { once: true });
  startPatrol();
}

function mountSavings(root, onSubmit) {
  const controller = new AbortController();
  const { signal } = controller;
  const language = root.querySelector(".shell").lang;
  const messages = JSON.parse(root.querySelector(".client-translations").textContent);
  const t = (key, values = {}) => messages[key].replace(/\{(\w+)\}/g, (_, name) => values[name]);
  const form = root.querySelector("form");
  const changeLanguage = form.querySelector(".language-submit");
  for (const flag of root.querySelectorAll(".language-flags a")) {
    flag.addEventListener("click", event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      if (flag.getAttribute("aria-current") === "true") return;
      form.elements.language.value = flag.dataset.language;
      form.requestSubmit(changeLanguage);
    }, { signal });
  }
  const switchView = form.querySelector('[name="switch_view"]');
  if (!onSubmit) {
    const url = new URL(window.location.href);
    if (form.elements.view.value === "goal") url.searchParams.set("view", "goal");
    else url.searchParams.delete("view");
    if (url.href !== window.location.href) window.history.replaceState(null, "", url);
  }
  for (const link of root.querySelectorAll(".page-switch a")) {
    link.addEventListener("click", event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      if (link.getAttribute("aria-current") === "page") return;
      switchView.value = link.dataset.view;
      form.requestSubmit(switchView);
    }, { signal });
  }
  const selection = root.querySelector("#currency");
  const fields = Array.from(root.querySelectorAll("#initial, #monthly, #goal_amount, #goal_initial"));
  const chart = root.querySelector(".growth-chart");
  mountOptionalFields(root, signal);
  for (const field of fields) mountAmountField(field, selection, signal);
  mountCurrency(root, selection, fields, chart?.dataset.currency, language, t, signal);
  mountInterestOptions(root, t, signal);
  mountGoose(root, signal);
  if (chart) {
    const option = Array.from(selection.options).find(option => option.value === chart.dataset.currency);
    mountGrowthChart(chart, currencyDetails(option), t, signal);
  }
  if (onSubmit) {
    form.addEventListener("submit", event => {
      event.preventDefault();
      onSubmit(Object.fromEntries(new FormData(form, event.submitter)));
    }, { signal });
    root.querySelector("[autofocus]")?.focus();
  }
  return () => controller.abort();
}

if (document.currentScript) mountSavings(document);
