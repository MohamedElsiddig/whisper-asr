"""P8.1 item 4: the assistant's fixed sentences (English and Arabic). Every sentence the server says is here; nothing
a model writes is ever used as a status line, a label or a path."""

MSG = {
    "refused": ("I can't do that. Try 'summarise my last recording' or say 'help'.",
                "لا أستطيع فعل ذلك. جرّب «لخّص آخر تسجيل» أو قل «مساعدة»."),
    "not_understood": ("I didn't understand — try 'summarise my last recording' or say 'help'.",
                       "لم أفهم — جرّب «لخّص آخر تسجيل» أو قل «مساعدة»."),
    "no_model": ("The assistant needs a text model for that — set one in System → Text model. Without one these work: "
                 "copy, open, record, status, help.",
                 "يحتاج المساعد إلى نموذج نصي لهذا الأمر — اختره من النظام ← الصياغة. بدونه تعمل: نسخ، فتح، تسجيل، حالة، مساعدة."),
    "no_recording": ("I couldn't find a recording called “{name}”.", "لم أجد تسجيلاً باسم «{name}»."),
    "no_last": ("There are no finished recordings yet.", "لا توجد تسجيلات مكتملة بعد."),
    "no_date": ("I couldn't find a recording from that day.", "لم أجد تسجيلاً من ذلك اليوم."),
    "no_dictation": ("There is no dictation to use yet.", "لا يوجد إملاء بعد."),
    "still_running": ("That recording is still transcribing — ask again when it's done.",
                      "التسجيل ما زال قيد التفريغ — اسأل مرة أخرى عند اكتماله."),
    "choose": ("Which one?", "أيّ واحد؟"),
    "no_hits": ("I couldn't find anything about “{q}”.", "لم أجد شيئاً عن «{q}»."),
    "ask_plain": ("Matches for “{q}” (no text model is set, so here are the lines themselves):",
                  "نتائج «{q}» (لا يوجد نموذج نصي، فهذه هي الأسطر نفسها):"),
    "too_long_translate": ("That transcript is too long to translate here — open the recording to make a translation "
                           "document.", "هذا التفريغ أطول من أن يُترجم هنا — افتح التسجيل لإنشاء مستند الترجمة."),
    "too_long_copy": ("That transcript is too long to copy here — open the recording.",
                      "هذا التفريغ أطول من أن يُنسخ هنا — افتح التسجيل."),
    "empty": ("That recording has no text.", "هذا التسجيل لا نص فيه."),
    "copy_ready": ("Ready to copy.", "جاهز للنسخ."),
    "docs_off": ("Documents by voice are turned off in the Assistant settings.",
                 "المستندات بالصوت معطلة في إعدادات المساعد."),
    "no_provider": ("No document provider is set up — add one in System → Cloud AI.",
                    "لم يُضبط مزوّد مستندات — أضف واحداً من النظام ← المزوّدون."),
    "docs_confirm": ("Generate documents with {provider}{paid}?", "إنشاء المستندات عبر {provider}{paid}؟"),
    "paid": (" (cloud, paid)", " (سحابي، مدفوع)"),
    "docs_started": ("The documents are being written. Open the recording to see them when they are ready.",
                     "تُكتب المستندات الآن. افتح التسجيل لرؤيتها عند اكتمالها."),
    "docs_done": ("The documents are ready. Open the recording to see them.",
                  "المستندات جاهزة. افتح التسجيل لرؤيتها."),
    "docs_failed": ("The documents could not be generated — nothing changed.", "تعذّر إنشاء المستندات — لم يتغير شيء."),
    "docs_kept": ("Cancelled. A document run that had already started keeps running.",
                  "أُلغي. تشغيل المستندات الذي بدأ بالفعل يستمر."),
    "cloud_confirm": ("{what} — the transcript text will be sent to {provider} (cloud). Go ahead?",
                      "{what} — سيُرسل نص التفريغ إلى {provider} (سحابي). هل أتابع؟"),
    "expired": ("That question expired — ask again.", "انتهت صلاحية هذا السؤال — اسأل مرة أخرى."),
    "docs_changed": ("The document provider changed since you were asked — ask again.",
                     "تغيّر مزوّد المستندات منذ سؤالك — اسأل مرة أخرى."),
    "too_long_summary": ("That recording is too long to summarise here — open it and use the documents instead.",
                         "هذا التسجيل أطول من أن يُلخّص هنا — افتحه واستخدم المستندات."),
    "long_confirm": ("This recording is {minutes} min long. Summarising it takes {estimate}{where}. Go ahead?",
                     "مدة هذا التسجيل {minutes} دقيقة. التلخيص يستغرق {estimate}{where}. هل أتابع؟"),
    "record_start": ("Opening the Record page — press Record there.", "أفتح صفحة التسجيل — اضغط تسجيل هناك."),
    "record_stop": ("Opening the Record page — press Stop there.", "أفتح صفحة التسجيل — اضغط إيقاف هناك."),
    "nothing_to_read": ("There is no answer to read yet.", "لا توجد إجابة لقراءتها بعد."),
    "no_voice": ("No voice installed — download one in System → Voices.",
                 "لا يوجد صوت مثبّت — نزّل واحداً من النظام ← الأصوات."),
    "status": ("The worker is {worker}{model}, {queued} queued, {running} running.",
               "العامل {worker}{model}، {queued} في الانتظار، {running} قيد التشغيل."),
    "online": ("online", "متصل"), "offline": ("offline", "غير متصل"),
    "summary_bad": ("I couldn't write a trustworthy summary — try again.",
                    "تعذّر كتابة ملخص موثوق — حاول مرة أخرى."),
    "numbers": ("Numbers in this summary could not be checked.", "تعذّر التحقق من الأرقام في هذا الملخص."),
    "model_failed": ("The text model failed — nothing changed.", "فشل النموذج النصي — لم يتغير شيء."),
    "timeout": ("That took longer than {sec} s.", "استغرق ذلك أكثر من {sec} ثانية."),
    "cancelled": ("Cancelled.", "أُلغي."),
    "declined": ("Okay, not doing it.", "حسناً، لن أنفّذ."),
    "see_rest": ("…see the rest on screen.", "…راجع بقية النص على الشاشة."),
    "no_help_model": ("", ""),
    "note_confirm": ("Add this to your notes: “{text}”?", "إضافة هذا إلى ملاحظاتك: «{text}»؟"),
    "note_empty": ("What should I add to your notes?", "ماذا أضيف إلى ملاحظاتك؟"),
    "note_too_long": ("Your Inbox note is full — open Notes to make room.",
                      "ملاحظة الوارد ممتلئة — افتح الملاحظات لإفراغ مساحة."),
    "note_failed": ("I couldn't add that to your notes — nothing changed.",
                    "تعذّرت إضافته إلى ملاحظاتك — لم يتغير شيء."),
    "help": (
        "You can ask: summarise my last recording · what did I say about the budget? · copy my last transcript · "
        "translate my last dictation to Arabic · generate the documents for my last recording · open my last "
        "recording · start recording · read it aloud · is the worker online? Add “and read it aloud” to hear the answer.",
        "يمكنك أن تقول: لخّص آخر تسجيل · ماذا قلت عن الميزانية؟ · انسخ آخر تفريغ · ترجم آخر إملاء إلى الإنجليزية · "
        "أنشئ المستندات لآخر تسجيل · افتح آخر تسجيل · ابدأ التسجيل · اقرأها بصوت عالٍ · هل العامل متصل؟ "
        "أضف «واقرأه» لسماع الإجابة."),
}

# the ten commands with an English and an Arabic example (GET /api/dictation/assistant `commands`)
COMMANDS = [
    ("summarise", "Summarise my last recording", "لخّص آخر تسجيل"),
    ("ask", "What did I say about the budget?", "ماذا قلت عن الميزانية؟"),
    ("copy_transcript", "Copy my last transcript", "انسخ آخر تفريغ"),
    ("translate_transcript", "Translate my last dictation to Arabic", "ترجم آخر إملاء إلى الإنجليزية"),
    ("documents", "Generate the documents for my last recording", "أنشئ المستندات لآخر تسجيل"),
    ("open", "Open my last recording", "افتح آخر تسجيل"),
    ("record", "Start recording", "ابدأ التسجيل"),
    ("speak", "Read it aloud", "اقرأها بصوت عالٍ"),
    ("status", "Is the worker online?", "هل العامل متصل؟"),
    ("help", "What can you do?", "ماذا تستطيع أن تفعل؟"),
]

UNDERSTOOD = {
    "summarise": ("Summarise {what}", "تلخيص {what}"),
    "ask": ("Search your recordings", "البحث في تسجيلاتك"),
    "copy_transcript": ("Copy the transcript of {what}", "نسخ تفريغ {what}"),
    "translate_transcript": ("Translate {what} to {lang}", "ترجمة {what} إلى {lang}"),
    "documents": ("Generate documents for {what}", "إنشاء مستندات لـ {what}"),
    "open": ("Open {what}", "فتح {what}"),
    "record": ("Open the Record page", "فتح صفحة التسجيل"),
    "speak": ("Read the last answer aloud", "قراءة آخر إجابة بصوت عالٍ"),
    "status": ("Check the worker", "فحص العامل"),
    "help": ("Show what I can do", "عرض ما أستطيع فعله"),
    "note_add": ("Add to your notes", "الإضافة إلى ملاحظاتك"),
}


def t(key: str, lang: str = "en", **kw) -> str:
    en, ar = MSG[key]
    text = ar if lang == "ar" else en
    return text.format(**kw) if kw else text
