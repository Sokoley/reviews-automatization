const ozonReviewsList = document.getElementById("ozonReviewsList");
const ozonLoader = document.getElementById("ozonLoader");
const ozonError = document.getElementById("ozonError");
const ozonReviewsMeta = document.getElementById("ozonReviewsMeta");
const refreshOzonBtn = document.getElementById("refreshOzonBtn");
const generateAllBtn = document.getElementById("generateAllBtn");
const sendAllBtn = document.getElementById("sendAllBtn");
const generateAllProgress = document.getElementById("generateAllProgress");
const sendAllProgress = document.getElementById("sendAllProgress");
const productFilter = document.getElementById("productFilter");
const topicFilter = document.getElementById("topicFilter");

const REVIEW_TOPICS = [
  { id: "no-claim", label: "Нет конкретной претензии" },
  { id: "wrong-product", label: "Не тот товар" },
  { id: "changed-mind", label: "Передумал брать" },
  { id: "packaging", label: "Упаковка и доставка" },
  { id: "smell", label: "Запах" },
  { id: "coagulation", label: "Масло свернулось" },
  { id: "coking", label: "Коксуется" },
  { id: "oil-use", label: "Расход масла" },
  { id: "noise", label: "Шум и стук" },
  { id: "damage", label: "Поломка" },
  { id: "weak-effect", label: "Слабый эффект" },
  { id: "other", label: "Другая тема" },
];

const VAGUE_TOKENS = new Set([
  "норм", "норма", "нормально", "нормас", "ок", "окей", "хорошо", "ничего",
  "ниче", "средне", "сойдет", "пойдет", "обычно", "масло", "ладно", "годится",
  "удовл", "удовлетворительно",
]);

let ozonReviews = [];
let ozonMeta = {};
let ozonRepliesEnabled = false;
let generatingAll = false;
let sendingAll = false;
const reviewStates = new Map();

function defaultReviewState() {
  return {
    status: "idle",
    answer: null,
    isNewQuestion: false,
    reusedFromBase: false,
    bestScore: null,
    knowledgeSource: null,
    error: null,
    sendStatus: "idle",
    sendError: null,
  };
}

function getReviewState(reviewId) {
  if (!reviewStates.has(reviewId)) {
    reviewStates.set(reviewId, defaultReviewState());
  }
  return reviewStates.get(reviewId);
}

async function loadStatus() {
  const res = await fetch("/api/status");
  const data = await res.json();

  document.getElementById("indexStatus").textContent = data.index_ready
    ? data.entries_hint
    : "не найден";
  document.getElementById("indexStatus").className = data.index_ready ? "ok" : "bad";

  document.getElementById("apiStatus").textContent = data.api_key_set ? "подключён" : "нет ключа";
  document.getElementById("apiStatus").className = data.api_key_set ? "ok" : "bad";

  document.getElementById("ozonStatus").textContent = data.ozon_api_set ? "подключён" : "нет ключей";
  document.getElementById("ozonStatus").className = data.ozon_api_set ? "ok" : "bad";

  document.getElementById("modelStatus").textContent = data.model;
  ozonRepliesEnabled = Boolean(data.ozon_replies_enabled);

  if (data.ozon_api_set) {
    loadOzonReviews(false);
  } else {
    ozonReviewsMeta.textContent = "Добавьте OZON_CLIENT_ID и OZON_API_KEY в .env";
    ozonReviewsList.innerHTML = "<p class=\"placeholder\">Ozon API не настроен</p>";
    refreshOzonBtn.disabled = true;
    generateAllBtn.disabled = true;
    sendAllBtn.disabled = true;
  }
}

function asText(value, fallback) {
  if (typeof value === "string" && value.trim()) {
    return value;
  }
  if (Array.isArray(value)) {
    const parts = value
      .map((item) => {
        if (typeof item === "string") return item;
        if (item && typeof item.msg === "string") return item.msg;
        return "";
      })
      .filter(Boolean);
    return parts.join("; ") || fallback;
  }
  if (value && typeof value === "object" && typeof value.msg === "string") {
    return value.msg;
  }
  return fallback;
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function reviewProductLabel(review) {
  return asText(review.product_name, "Название товара не найдено");
}

function normalizeReviewText(text) {
  return asText(text, "").toLowerCase().replaceAll("ё", "е");
}

function meaningfulTokens(text) {
  return (text.match(/[a-zа-я0-9]+/g) || []).filter(
    (token) => token.length > 2 && !["как", "это", "все", "для", "при", "уже", "нет", "так", "очень", "или", "только"].includes(token),
  );
}

function reviewTopicId(review) {
  const text = normalizeReviewText(review.text);
  const letters = (text.match(/[а-яa-z]/g) || []).length;
  if (letters < 3) return "no-claim";
  if (/не\s+тот\s+товар|не\s+та\s+марк|не\s+той\s+марк|перепутал|пришл\w*\s+не\s+то\b|пришл\w*\s+не\s+тот\b/.test(text)) {
    return "wrong-product";
  }
  if (/передумал|не\s+стал\s+брать|не\s+буду\s+брать/.test(text)) return "changed-mind";
  if (/упаков|помят|вскрыт|достав|крышк|коробк|пакет/.test(text)) return "packaging";
  if (/запах|воня|аромат/.test(text)) return "smell";
  if (/свернул|сгустк|эмульс/.test(text)) return "coagulation";
  if (/ка+ксу|коксу/.test(text)) return "coking";
  if (/расход|угар|долив|жрет|подъеда/.test(text)) return "oil-use";
  if (/шум|стук|гремит|воет/.test(text)) return "noise";
  if (/полом|заклинил|вышел из строя|ремонт/.test(text)) return "damage";
  if (/слаб|не работ|не очень|нет эффект|аналог|маркетинг|не помог|не понрав/.test(text)) {
    return "weak-effect";
  }
  const tokens = meaningfulTokens(text);
  const vague = text.length <= 80 && tokens.length > 0 && tokens.every((token) => VAGUE_TOKENS.has(token));
  if (vague || tokens.length === 0) return "no-claim";
  return "other";
}

function topicLabel(topicId) {
  return REVIEW_TOPICS.find((topic) => topic.id === topicId)?.label || "Другая тема";
}

function visibleReviews() {
  return ozonReviews.filter((review) => {
    if (productFilter.value && reviewProductLabel(review) !== productFilter.value) return false;
    if (topicFilter.value && reviewTopicId(review) !== topicFilter.value) return false;
    return true;
  });
}

function fillFilters() {
  const selectedProduct = productFilter.value;
  const selectedTopic = topicFilter.value;
  const productCounts = new Map();
  const topicCounts = new Map();

  for (const review of ozonReviews) {
    const product = reviewProductLabel(review);
    productCounts.set(product, (productCounts.get(product) || 0) + 1);
    const topic = reviewTopicId(review);
    topicCounts.set(topic, (topicCounts.get(topic) || 0) + 1);
  }

  const productOptions = [...productCounts.entries()].sort(
    (left, right) => right[1] - left[1] || left[0].localeCompare(right[0], "ru"),
  );
  productFilter.innerHTML = `<option value="">Все товары (${ozonReviews.length})</option>${productOptions
    .map(([name, count]) => {
      const shown = name.length > 90 ? `${name.slice(0, 87)}…` : name;
      return `<option value="${escapeHtml(name)}">${escapeHtml(shown)} (${count})</option>`;
    })
    .join("")}`;
  productFilter.value = selectedProduct && productCounts.has(selectedProduct) ? selectedProduct : "";

  const topicOptions = REVIEW_TOPICS.filter((topic) => topicCounts.has(topic.id));
  topicFilter.innerHTML = `<option value="">Все темы (${ozonReviews.length})</option>${topicOptions
    .map((topic) => `<option value="${topic.id}">${escapeHtml(topic.label)} (${topicCounts.get(topic.id)})</option>`)
    .join("")}`;
  topicFilter.value = selectedTopic && topicCounts.has(selectedTopic) ? selectedTopic : "";

  const hasReviews = ozonReviews.length > 0;
  productFilter.disabled = !hasReviews;
  topicFilter.disabled = !hasReviews;
}

function formatDate(value) {
  if (!value) return "дата не указана";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("ru-RU", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function showOzonError(message) {
  ozonError.textContent = message;
  ozonError.classList.remove("hidden");
}

function clearOzonError() {
  ozonError.textContent = "";
  ozonError.classList.add("hidden");
}

function setOzonLoading(isLoading) {
  ozonLoader.classList.toggle("hidden", !isLoading);
  refreshOzonBtn.disabled = isLoading || generatingAll || sendingAll;
}

function setGenerateAllProgress(current, total) {
  if (!total) {
    generateAllProgress.classList.add("hidden");
    generateAllProgress.textContent = "";
    return;
  }
  generateAllProgress.classList.remove("hidden");
  generateAllProgress.textContent = `Генерация ответов: ${current} из ${total}…`;
}

function setSendAllProgress(current, total) {
  if (!total) {
    sendAllProgress.classList.add("hidden");
    sendAllProgress.textContent = "";
    return;
  }
  sendAllProgress.classList.remove("hidden");
  sendAllProgress.textContent = `Отправка в Ozon: ${current} из ${total}…`;
}

function countReadyToSend() {
  return visibleReviews().filter((review) => {
    const state = getReviewState(review.id);
    return state.status === "done" && state.answer && state.sendStatus !== "sent";
  }).length;
}

function updateActionButtons() {
  const visible = visibleReviews();
  generateAllBtn.disabled = generatingAll || sendingAll || !visible.length;
  sendAllBtn.disabled =
    !ozonRepliesEnabled || generatingAll || sendingAll || countReadyToSend() === 0;
}

function answerBadgeHtml(state) {
  if (state.status !== "done" || !state.answer) {
    return "";
  }

  let badgeClass = "adapted";
  let badgeText = "Ответ адаптирован из базы знаний";

  if (state.isNewQuestion) {
    badgeClass = "new-question";
    badgeText = "Ответ на новый вопрос";
  } else if (state.reusedFromBase) {
    badgeClass = "from-base";
    badgeText = "Ответ из базы знаний";
  }

  if (state.sendStatus === "sent") {
    badgeClass = "sent-to-ozon";
    badgeText = "Отправлено в Ozon";
  }

  const sourceLabel =
    state.knowledgeSource === "ozon"
      ? "База знаний"
      : state.knowledgeSource === "legacy"
        ? "Старая база"
        : "";
  const scoreHint =
    state.bestScore !== null
      ? `<div class="score-hint">${sourceLabel ? `${sourceLabel} · ` : ""}Смысловое сходство с базой: ${(state.bestScore * 100).toFixed(0)}%</div>`
      : "";

  return `
    <div class="answer-badge ${badgeClass}">${badgeText}</div>
    ${scoreHint}
  `;
}

function answerBodyHtml(state) {
  if (state.status === "loading") {
    return `<div class="ozon-answer-loading">Генерация ответа…</div>`;
  }

  if (state.status === "error") {
    return `<div class="ozon-answer-error">${escapeHtml(state.error || "Ошибка генерации")}</div>`;
  }

  if (state.status === "done" && state.answer) {
    return `<div class="ozon-answer-text">${escapeHtml(state.answer)}</div>`;
  }

  return `<p class="placeholder ozon-answer-placeholder">Ответ ещё не сгенерирован</p>`;
}

function renderOzonReviews(reviews, meta = {}) {
  ozonReviews = reviews;
  ozonMeta = meta;
  fillFilters();
  paintOzonReviews();
}

function paintOzonReviews() {
  const reviews = visibleReviews();
  const { cached = false, replies_enabled = ozonRepliesEnabled } = ozonMeta;
  ozonRepliesEnabled = replies_enabled;
  const sendHint = ozonRepliesEnabled ? " · отправка включена" : " · отправка отключена";
  const shownHint = reviews.length === ozonReviews.length ? "" : ` · показано ${reviews.length}`;
  ozonReviewsMeta.textContent = ozonReviews.length
    ? `${ozonReviews.length} отзывов${shownHint} · оценка 1–3${cached ? " · из кэша" : ""}${sendHint}`
    : "0 отзывов";
  updateActionButtons();

  if (!ozonReviews.length) {
    ozonReviewsList.innerHTML = "<p class=\"placeholder\">Неотвеченных отзывов с текстом и оценкой 1–3 не найдено</p>";
    return;
  }

  if (!reviews.length) {
    ozonReviewsList.innerHTML = "<p class=\"placeholder\">Нет отзывов по выбранному фильтру</p>";
    return;
  }

  ozonReviewsList.innerHTML = reviews
    .map((review) => {
      const state = getReviewState(review.id);
      const metaLine = [
        `★ ${review.rating}`,
        review.sku ? `SKU ${review.sku}` : null,
        formatDate(review.published_at),
      ]
        .filter(Boolean)
        .join(" · ");

      const productTitle = review.product_name || "Название товара не найдено";
      const canCopy = state.status === "done" && Boolean(state.answer);
      const regenLabel = state.status === "done" ? "Перегенерировать" : "Сгенерировать";
      const canSend =
        ozonRepliesEnabled &&
        state.status === "done" &&
        Boolean(state.answer) &&
        state.sendStatus !== "sent" &&
        state.sendStatus !== "sending";
      const sendLabel = state.sendStatus === "sent" ? "Отправлено" : "Отправить в Ozon";
      const sendErrorHtml =
        state.sendStatus === "error" && state.sendError
          ? `<div class="ozon-send-error">${escapeHtml(state.sendError)}</div>`
          : "";

      return `
        <article class="ozon-review-card" data-review-id="${escapeHtml(review.id)}">
          <div class="ozon-review-top">
            <span class="ozon-rating">${escapeHtml(metaLine)}</span>
            <span>#${escapeHtml(review.id.slice(-8))}</span>
          </div>
          <p class="ozon-review-product">${escapeHtml(productTitle)}</p>
          <p class="ozon-review-topic">${escapeHtml(topicLabel(reviewTopicId(review)))}</p>
          <p class="ozon-review-text">${escapeHtml(asText(review.text, "Без текста"))}</p>

          <div class="ozon-answer-block${state.isNewQuestion ? " is-new-question" : ""}">
            ${answerBadgeHtml(state)}
            ${answerBodyHtml(state)}
            ${sendErrorHtml}
          </div>

          <div class="ozon-review-actions">
            <button
              type="button"
              class="btn secondary small"
              data-regenerate="${escapeHtml(review.id)}"
              ${state.status === "loading" || generatingAll || sendingAll ? "disabled" : ""}
            >${regenLabel}</button>
            <button
              type="button"
              class="btn ghost small"
              data-copy="${escapeHtml(review.id)}"
              ${canCopy ? "" : "disabled"}
            >Копировать</button>
            <button
              type="button"
              class="btn primary small${canSend ? " danger" : ""}"
              data-send="${escapeHtml(review.id)}"
              ${canSend && !generatingAll && !sendingAll ? "" : "disabled"}
            >${state.sendStatus === "sending" ? "Отправка…" : sendLabel}</button>
          </div>
        </article>
      `;
    })
    .join("");
}

async function loadOzonReviews(forceRefresh = false) {
  clearOzonError();
  setOzonLoading(true);

  try {
    const query = forceRefresh ? "?refresh=true&limit=300" : "?limit=300";
    const res = await fetch(`/api/ozon/reviews${query}`);
    const data = await res.json();

    if (!res.ok) {
      throw new Error(data.detail || "Не удалось загрузить отзывы из Ozon");
    }

    const loadedIds = new Set(data.reviews.map((review) => review.id));
    for (const reviewId of [...reviewStates.keys()]) {
      if (!loadedIds.has(reviewId)) {
        reviewStates.delete(reviewId);
      }
    }

    renderOzonReviews(data.reviews, {
      cached: data.cached,
      replies_enabled: data.replies_enabled,
    });
  } catch (err) {
    showOzonError(err.message);
    ozonReviewsList.innerHTML = "<p class=\"placeholder\">Не удалось загрузить отзывы</p>";
    ozonReviewsMeta.textContent = "ошибка загрузки";
    updateActionButtons();
  } finally {
    setOzonLoading(false);
  }
}

async function generateAnswerForReview(review) {
  if (!asText(review?.text, "").trim()) {
    const state = getReviewState(review.id);
    state.status = "error";
    state.error = "У отзыва нет текста";
    renderOzonReviews(ozonReviews, ozonMeta);
    return;
  }

  if (!review.sku && !review.product_name) {
    const state = getReviewState(review.id);
    state.status = "error";
    state.error = "Не указаны SKU и название товара";
    renderOzonReviews(ozonReviews, ozonMeta);
    return;
  }

  const state = getReviewState(review.id);
  state.status = "loading";
  state.error = null;
  renderOzonReviews(ozonReviews, ozonMeta);

  const payload = {
    review: asText(review.text, "").trim(),
    product_name: review.product_name || null,
    sku: review.sku || null,
    rating: review.rating || null,
    rag_only: false,
  };

  try {
    const res = await fetch("/api/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    const data = await res.json();
    if (!res.ok) {
      throw new Error(asText(data.detail, "Ошибка генерации"));
    }

    state.status = "done";
    state.answer = data.answer;
    state.isNewQuestion = data.is_new_question;
    state.reusedFromBase = data.reused_from_base;
    state.bestScore = data.best_match_score;
    state.knowledgeSource = data.knowledge_source || null;
    state.error = null;
    if (state.sendStatus !== "sent") {
      state.sendStatus = "idle";
      state.sendError = null;
    }
  } catch (err) {
    state.status = "error";
    state.error = err.message;
  }

  renderOzonReviews(ozonReviews, ozonMeta);
}

async function generateAllAnswers() {
  const queue = visibleReviews();
  if (generatingAll || !queue.length) {
    return;
  }

  generatingAll = true;
  updateActionButtons();
  clearOzonError();

  try {
    for (let index = 0; index < queue.length; index += 1) {
      setGenerateAllProgress(index + 1, queue.length);
      await generateAnswerForReview(queue[index]);
    }
  } finally {
    generatingAll = false;
    setGenerateAllProgress(0, 0);
    renderOzonReviews(ozonReviews, ozonMeta);
  }
}

async function sendRepliesToOzon(replies) {
  const res = await fetch("/api/ozon/replies/send", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ replies }),
  });
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data.detail || "Не удалось отправить ответы в Ozon");
  }
  return data;
}

function applySendResults(results) {
  for (const item of results) {
    const state = getReviewState(item.review_id);
    if (item.ok) {
      state.sendStatus = "sent";
      state.sendError = null;
    } else {
      state.sendStatus = "error";
      state.sendError = item.error || "Ошибка отправки";
    }
  }
}

async function sendAnswerForReview(review) {
  if (!ozonRepliesEnabled) {
    showOzonError("Отправка ответов в Ozon отключена");
    return;
  }

  const state = getReviewState(review.id);
  if (state.status !== "done" || !state.answer) {
    state.sendStatus = "error";
    state.sendError = "Сначала сгенерируйте ответ";
    renderOzonReviews(ozonReviews, ozonMeta);
    return;
  }

  if (state.sendStatus === "sent") {
    return;
  }

  state.sendStatus = "sending";
  state.sendError = null;
  renderOzonReviews(ozonReviews, ozonMeta);

  try {
    const data = await sendRepliesToOzon([
      { review_id: review.id, text: state.answer },
    ]);
    applySendResults(data.results);
  } catch (err) {
    state.sendStatus = "error";
    state.sendError = err.message;
  }

  renderOzonReviews(ozonReviews, ozonMeta);
}

async function sendAllAnswersToOzon() {
  if (sendingAll || !ozonRepliesEnabled) {
    return;
  }

  const pending = visibleReviews().filter((review) => {
    const state = getReviewState(review.id);
    return state.status === "done" && state.answer && state.sendStatus !== "sent";
  });

  if (!pending.length) {
    showOzonError("Нет сгенерированных ответов для отправки");
    return;
  }

  const confirmed = window.confirm(
    `Отправить ${pending.length} ответов в Ozon? Это действие опубликует ответы на маркетплейсе.`
  );
  if (!confirmed) {
    return;
  }

  sendingAll = true;
  updateActionButtons();
  clearOzonError();

  try {
    for (let index = 0; index < pending.length; index += 1) {
      setSendAllProgress(index + 1, pending.length);
      await sendAnswerForReview(pending[index]);
    }
  } finally {
    sendingAll = false;
    setSendAllProgress(0, 0);
    renderOzonReviews(ozonReviews, ozonMeta);
  }
}

ozonReviewsList.addEventListener("click", async (event) => {
  const regenerateBtn = event.target.closest("[data-regenerate]");
  if (regenerateBtn) {
    const review = ozonReviews.find((item) => item.id === regenerateBtn.dataset.regenerate);
    if (review && !generatingAll) {
      await generateAnswerForReview(review);
    }
    return;
  }

  const copyBtn = event.target.closest("[data-copy]");
  if (copyBtn) {
    const state = getReviewState(copyBtn.dataset.copy);
    if (!state.answer) {
      return;
    }

    await navigator.clipboard.writeText(state.answer);
    const originalText = copyBtn.textContent;
    copyBtn.textContent = "Скопировано";
    setTimeout(() => {
      copyBtn.textContent = originalText;
    }, 1500);
    return;
  }

  const sendBtn = event.target.closest("[data-send]");
  if (sendBtn) {
    const review = ozonReviews.find((item) => item.id === sendBtn.dataset.send);
    if (review && !generatingAll && !sendingAll) {
      const state = getReviewState(review.id);
      if (state.sendStatus !== "sent") {
        const confirmed = window.confirm("Отправить этот ответ в Ozon?");
        if (confirmed) {
          await sendAnswerForReview(review);
        }
      }
    }
  }
});

generateAllBtn.addEventListener("click", () => {
  generateAllAnswers().catch((err) => {
    showOzonError(err.message || "Не удалось сгенерировать ответы");
  });
});

sendAllBtn.addEventListener("click", () => {
  sendAllAnswersToOzon().catch((err) => {
    showOzonError(err.message || "Не удалось отправить ответы в Ozon");
  });
});

refreshOzonBtn.addEventListener("click", () => loadOzonReviews(true));
productFilter.addEventListener("change", () => paintOzonReviews());
topicFilter.addEventListener("change", () => paintOzonReviews());

loadStatus().catch(() => {
  showOzonError("Не удалось загрузить статус сервиса.");
});
