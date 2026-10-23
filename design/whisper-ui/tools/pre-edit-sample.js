/**
 * Sample transcript lines on the real job page, for #39 (edit a line) and #40 (suggestions).
 *
 *   window.__PRE = { long: true }   add a long line (the "long line" state)
 *
 * The real recording's transcript stays out of the repo, so the lines are replaced by sample
 * text with the same shape (Arabic + English, names, one long line). The real card, toolbar,
 * player, stats and CSS are untouched; the real `.segs` / `.ftext` are hidden and a sample copy
 * with the real classes is inserted next to them.
 */
(() => {
  const PRE = window.__PRE || {};
  const LINES = [
    ["en", "00:00", "Let's start with the budget for the new request."],
    ["ar", "00:05", "أنا أبغى أسوي طلب جديد على نفس الميزانية."],
    ["ar", "00:08", PRE.long
      ? "أنا أعرف إن الموضوع ممكن يتأجل أسبوع، لكن إذا وصلنا رد من الشركة قبل يوم الأحد نقدر نبدأ بالمراجعة الداخلية ونرسل النسخة النهائية للعميل في نفس الأسبوع، وأتوقع إن الفريق الثاني ما عنده مانع إذا وضّحنا الميزانية من البداية، وكمان لازم نتفق على صيغة العرض قبل الاجتماع الجاي مع سابك عشان ما يتكرر اللي صار المرة الماضية."
      : "نواف الحربى قال إن الفريق يحتاج موافقة قبل يوم الخميس."],
    ["en", "00:14", "Nawaf Al-Harbi will send the numbers tonight."],
    ["ar", "00:18", "وممكن نكون ملزومين نراجع العقد مع شركة سابك."],
    ["ar", "00:25", "مها بتجهز العرض التقديمي الأسبوع الجاي."],
    ["en", "00:28", "The subsidiary general manager asked for a shorter summary."],
    ["ar", "00:34", "أنا أعرف إن الموضوع ممكن يتأجل أسبوع."],
    ["ar", "00:43", "داود أرسل الملف على الإيميل أمس."],
    ["ar", "00:51", "مطلوب منا نقول مدة التسليم في العرض."],
    ["en", "01:01", "Let's keep the delivery date at fourteen days."],
    ["ar", "01:07", "حسنًا، نبدأ بالملف الأول."],
  ];
  const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;");

  const segsHTML = () => `<ol class="segs sample" dir="rtl" lang="ar" aria-label="Transcript segments">
    ${LINES.map(([lang, ts, text]) => `<li data-ts="${ts}">
      <button type="button" class="ts" dir="ltr" aria-label="Play from ${ts}">${ts}</button>
      <p dir="${lang === "ar" ? "rtl" : "auto"}">${esc(text)}</p>
    </li>`).join("")}
  </ol>`;

  const FPARAS = [
    { dir: "rtl", s: [
      "أنا أبغى أسوي طلب جديد على نفس الميزانية.",
      "نواف الحربي قال إن الفريق يحتاج موافقة قبل يوم الخميس.",
      "وممكن نكون ملزومين نراجع العقد مع شركة سابك.",
    ] },
    { dir: "ltr", s: [
      "Nawaf Al-Harbi will send the numbers tonight.",
      "The subsidiary general manager asked for a shorter summary.",
    ] },
    { dir: "rtl", s: [
      "مها بتجهز العرض التقديمي الأسبوع الجاي.",
      "داود أرسل الملف على الإيميل أمس.",
    ] },
  ];
  const ftextHTML = () => `<div class="ftext sample" dir="auto" lang="ar" aria-label="Full transcript">
    ${FPARAS.map((p) => `<p dir="${p.dir}">${p.s.map((t) => `<span class="fs seek">${esc(t)} </span>`).join("")}</p>`).join("")}
  </div>`;

  const build = () => {
    const card = document.querySelector(".card.job.done");
    if (!card) return false;
    const realSegs = card.querySelector("ol.segs:not(.sample)");
    const realText = card.querySelector(".ftext:not(.sample)");
    if (!realSegs && !realText) return false;
    if (!card.querySelector("ol.segs.sample") && realSegs) {
      realSegs.style.display = "none";
      realSegs.insertAdjacentHTML("afterend", segsHTML());
    }
    if (!card.querySelector(".ftext.sample") && realText) {
      realText.style.display = "none";
      realText.insertAdjacentHTML("afterend", ftextHTML());
    }
    return true;
  };

  build();
  if (window.__PRE_TIMER) clearInterval(window.__PRE_TIMER);
  window.__PRE_TIMER = setInterval(() => {
    if (!document.querySelector(".segs.sample")) build();
  }, 500);
  window.__PRE_APPLIED = true;
})();
