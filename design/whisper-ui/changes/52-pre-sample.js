/* #52 capture helper (not a proposal): replace the owner's transcript lines and local paths with SAMPLE text
 * before any screenshot, so no meeting content ends up in review images. Client-side only. */
(() => {
  const AR = ["نراجع اليوم ميزانية الربع الرابع ونحدد الأولويات.", "سأرسل العرض المحدث قبل يوم الخميس.", "نحتاج موافقة الفريق المالي على الأرقام.", "الموعد النهائي للإطلاق نهاية الشهر.", "هل يمكن مشاركة الشاشة لنرى الجدول؟", "سأتواصل مع المورد بخصوص التسعير."];
  const EN = ["Let's go through the Q4 budget first.", "I'll send the updated deck before Thursday.", "Finance still needs to sign off on these numbers.", "Launch is planned for the end of the month.", "Can you share your screen so we can see the plan?", "I'll follow up with the vendor on pricing."];
  const pick = (el, i) => (/[؀-ۿ]/.test(el.textContent) ? AR : EN)[i % 6];
  const run = () => {
    document.querySelectorAll(".segs li p, .ftext p, .fs").forEach((el, i) => { if (!el.dataset.s52) { el.textContent = "[sample] " + pick(el, i); el.dataset.s52 = 1; } });
    document.querySelectorAll(".dtit").forEach((el) => { if (!el.dataset.s52) { el.textContent = "[sample] Meeting notes"; el.dataset.s52 = 1; } });
    document.querySelectorAll(".dsaved code, .dsaved .mono").forEach((el) => { if (!el.dataset.s52) { el.textContent = "~/Downloads/whisper-asr/<job>/"; el.dataset.s52 = 1; } });
    document.querySelectorAll("td, .mono, .u, dd, span").forEach((el) => { if (el.children.length === 0 && /\/Users\/[^/\s]+/.test(el.textContent)) el.textContent = el.textContent.replace(/\/Users\/[^/\s]+/g, "/Users/you"); });
  };
  run(); window.__S52_APPLIED = true;
  if (!window.__S52_PRE) { window.__S52_PRE = new MutationObserver(run); window.__S52_PRE.observe(document.body, { childList: true, subtree: true }); }
})();
