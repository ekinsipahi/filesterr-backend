"""
apps/promoted/i18n.py (Linksterr gateway/promoted_i18n.py kopyası; birlikte güncelle) — Instagram, TikTok ve YouTube gate metni, ziyaretçinin dilinde
(owner 2026-11-03: "follow + son postu like + comment desin, her dilde; dili
navigator'dan bulsun").

Sunucu İngilizce basar; sayfadaki küçük script navigator.languages'ten ilk
eşleşen dili seçip metinleri değiştirir (bilinmeyen dil → İngilizce kalır).
{h} = Instagram kullanıcı adı. Anahtarlar:
  step  üst etiket      title  başlık        body  açıklama
  cta   Instagram butonu done  devam butonu  wait  follow'dan önce ipucu
  ok    follow'dan sonra ipucu
Sağlayıcı/ağ adı YOK (user-facing).
"""
import re

RTL = {"ar", "fa", "ur"}

STRINGS = {
    "en": {"step": "Step 1 of 2 · Instagram",
           "title": "Follow @{h}, then like and comment on the latest post",
           "body": "Open the profile, tap Follow, like the newest post and leave a comment. Then come back here to continue.",
           "cta": "Follow @{h} on Instagram", "done": "Done — Continue →",
           "wait": "Tap the Instagram button above first to continue.", "ok": "Done? Tap Continue below ↓"},
    "tr": {"step": "Adım 1 / 2 · Instagram",
           "title": "@{h} hesabını takip et, son gönderiyi beğen ve yorum yap",
           "body": "Profili aç, Takip Et'e dokun, en son gönderiyi beğen ve bir yorum bırak. Sonra devam etmek için buraya geri dön.",
           "cta": "Instagram'da @{h} hesabını takip et", "done": "Tamamladım — Devam →",
           "wait": "Devam etmek için önce yukarıdaki Instagram butonuna dokun.", "ok": "Bitti mi? Aşağıdan Devam'a dokun ↓"},
    "es": {"step": "Paso 1 de 2 · Instagram",
           "title": "Sigue a @{h}, dale me gusta y comenta la última publicación",
           "body": "Abre el perfil, toca Seguir, dale me gusta a la publicación más reciente y deja un comentario. Luego vuelve aquí para continuar.",
           "cta": "Seguir a @{h} en Instagram", "done": "Listo — Continuar →",
           "wait": "Primero toca el botón de Instagram de arriba para continuar.", "ok": "¿Listo? Toca Continuar abajo ↓"},
    "pt": {"step": "Passo 1 de 2 · Instagram",
           "title": "Siga @{h}, curta e comente a última publicação",
           "body": "Abra o perfil, toque em Seguir, curta a publicação mais recente e deixe um comentário. Depois volte aqui para continuar.",
           "cta": "Seguir @{h} no Instagram", "done": "Pronto — Continuar →",
           "wait": "Toque primeiro no botão do Instagram acima para continuar.", "ok": "Pronto? Toque em Continuar abaixo ↓"},
    "fr": {"step": "Étape 1 sur 2 · Instagram",
           "title": "Abonnez-vous à @{h}, puis aimez et commentez la dernière publication",
           "body": "Ouvrez le profil, appuyez sur S'abonner, aimez la publication la plus récente et laissez un commentaire. Revenez ensuite ici pour continuer.",
           "cta": "Suivre @{h} sur Instagram", "done": "C'est fait — Continuer →",
           "wait": "Appuyez d'abord sur le bouton Instagram ci-dessus pour continuer.", "ok": "C'est fait ? Appuyez sur Continuer ci-dessous ↓"},
    "de": {"step": "Schritt 1 von 2 · Instagram",
           "title": "Folge @{h}, like und kommentiere den neuesten Beitrag",
           "body": "Öffne das Profil, tippe auf Folgen, like den neuesten Beitrag und hinterlasse einen Kommentar. Komm dann hierher zurück, um fortzufahren.",
           "cta": "@{h} auf Instagram folgen", "done": "Erledigt — Weiter →",
           "wait": "Tippe zuerst oben auf den Instagram-Button, um fortzufahren.", "ok": "Erledigt? Tippe unten auf Weiter ↓"},
    "it": {"step": "Passo 1 di 2 · Instagram",
           "title": "Segui @{h}, metti mi piace e commenta l'ultimo post",
           "body": "Apri il profilo, tocca Segui, metti mi piace al post più recente e lascia un commento. Poi torna qui per continuare.",
           "cta": "Segui @{h} su Instagram", "done": "Fatto — Continua →",
           "wait": "Tocca prima il pulsante Instagram qui sopra per continuare.", "ok": "Fatto? Tocca Continua qui sotto ↓"},
    "nl": {"step": "Stap 1 van 2 · Instagram",
           "title": "Volg @{h}, like en reageer op de nieuwste post",
           "body": "Open het profiel, tik op Volgen, like de nieuwste post en laat een reactie achter. Kom daarna hier terug om verder te gaan.",
           "cta": "Volg @{h} op Instagram", "done": "Klaar — Doorgaan →",
           "wait": "Tik eerst op de Instagram-knop hierboven om verder te gaan.", "ok": "Klaar? Tik hieronder op Doorgaan ↓"},
    "pl": {"step": "Krok 1 z 2 · Instagram",
           "title": "Obserwuj @{h}, polub i skomentuj najnowszy post",
           "body": "Otwórz profil, kliknij Obserwuj, polub najnowszy post i zostaw komentarz. Potem wróć tutaj, aby kontynuować.",
           "cta": "Obserwuj @{h} na Instagramie", "done": "Gotowe — Dalej →",
           "wait": "Najpierw kliknij przycisk Instagram powyżej, aby kontynuować.", "ok": "Gotowe? Kliknij Dalej poniżej ↓"},
    "ro": {"step": "Pasul 1 din 2 · Instagram",
           "title": "Urmărește @{h}, apreciază și comentează cea mai recentă postare",
           "body": "Deschide profilul, atinge Urmărește, apreciază cea mai nouă postare și lasă un comentariu. Apoi revino aici pentru a continua.",
           "cta": "Urmărește @{h} pe Instagram", "done": "Gata — Continuă →",
           "wait": "Atinge mai întâi butonul Instagram de mai sus pentru a continua.", "ok": "Gata? Atinge Continuă mai jos ↓"},
    "ru": {"step": "Шаг 1 из 2 · Instagram",
           "title": "Подпишитесь на @{h}, поставьте лайк и прокомментируйте последний пост",
           "body": "Откройте профиль, нажмите «Подписаться», поставьте лайк последнему посту и оставьте комментарий. Затем вернитесь сюда, чтобы продолжить.",
           "cta": "Подписаться на @{h} в Instagram", "done": "Готово — Продолжить →",
           "wait": "Чтобы продолжить, сначала нажмите кнопку Instagram выше.", "ok": "Готово? Нажмите «Продолжить» ниже ↓"},
    "uk": {"step": "Крок 1 з 2 · Instagram",
           "title": "Підпишіться на @{h}, поставте лайк і прокоментуйте останній допис",
           "body": "Відкрийте профіль, натисніть «Стежити», поставте лайк останньому допису й залиште коментар. Потім поверніться сюди, щоб продовжити.",
           "cta": "Стежити за @{h} в Instagram", "done": "Готово — Продовжити →",
           "wait": "Щоб продовжити, спершу натисніть кнопку Instagram вище.", "ok": "Готово? Натисніть «Продовжити» нижче ↓"},
    "ar": {"step": "الخطوة 1 من 2 · Instagram",
           "title": "تابِع ‎@{h}‎ ثم أعجب بآخر منشور واترك تعليقًا",
           "body": "افتح الملف الشخصي، واضغط على «متابعة»، ثم أعجب بأحدث منشور واترك تعليقًا. بعد ذلك عُد إلى هنا للاستمرار.",
           "cta": "تابِع ‎@{h}‎ على Instagram", "done": "تم — استمرار ←",
           "wait": "اضغط أولًا على زر Instagram في الأعلى للاستمرار.", "ok": "انتهيت؟ اضغط «استمرار» بالأسفل ↓"},
    "fa": {"step": "مرحله ۱ از ۲ · Instagram",
           "title": "‎@{h}‎ را دنبال کنید، آخرین پست را لایک کنید و کامنت بگذارید",
           "body": "پروفایل را باز کنید، روی «دنبال کردن» بزنید، جدیدترین پست را لایک کنید و یک کامنت بگذارید. سپس برای ادامه به اینجا برگردید.",
           "cta": "دنبال کردن ‎@{h}‎ در Instagram", "done": "انجام شد — ادامه ←",
           "wait": "برای ادامه، ابتدا روی دکمه Instagram در بالا بزنید.", "ok": "انجام شد؟ روی «ادامه» در پایین بزنید ↓"},
    "ur": {"step": "مرحلہ 1 از 2 · Instagram",
           "title": "‎@{h}‎ کو فالو کریں، تازہ ترین پوسٹ کو لائک کریں اور کمنٹ کریں",
           "body": "پروفائل کھولیں، Follow پر ٹیپ کریں، تازہ ترین پوسٹ کو لائک کریں اور ایک کمنٹ کریں۔ پھر جاری رکھنے کے لیے یہاں واپس آئیں۔",
           "cta": "Instagram پر ‎@{h}‎ کو فالو کریں", "done": "ہو گیا — جاری رکھیں ←",
           "wait": "جاری رکھنے کے لیے پہلے اوپر والے Instagram بٹن پر ٹیپ کریں۔", "ok": "ہو گیا؟ نیچے «جاری رکھیں» پر ٹیپ کریں ↓"},
    "hi": {"step": "चरण 1 / 2 · Instagram",
           "title": "@{h} को फ़ॉलो करें, नई पोस्ट को लाइक करें और कमेंट करें",
           "body": "प्रोफ़ाइल खोलें, Follow पर टैप करें, सबसे नई पोस्ट को लाइक करें और एक कमेंट करें। फिर आगे बढ़ने के लिए यहाँ वापस आएँ।",
           "cta": "Instagram पर @{h} को फ़ॉलो करें", "done": "हो गया — आगे बढ़ें →",
           "wait": "आगे बढ़ने के लिए पहले ऊपर Instagram बटन पर टैप करें।", "ok": "हो गया? नीचे आगे बढ़ें पर टैप करें ↓"},
    "bn": {"step": "ধাপ ১ / ২ · Instagram",
           "title": "@{h} কে ফলো করুন, সর্বশেষ পোস্টে লাইক ও কমেন্ট করুন",
           "body": "প্রোফাইল খুলুন, Follow-এ ট্যাপ করুন, সর্বশেষ পোস্টে লাইক দিন এবং একটি কমেন্ট করুন। তারপর চালিয়ে যেতে এখানে ফিরে আসুন।",
           "cta": "Instagram-এ @{h} কে ফলো করুন", "done": "হয়ে গেছে — চালিয়ে যান →",
           "wait": "চালিয়ে যেতে প্রথমে উপরের Instagram বোতামে ট্যাপ করুন।", "ok": "হয়ে গেছে? নিচে চালিয়ে যান-এ ট্যাপ করুন ↓"},
    "id": {"step": "Langkah 1 dari 2 · Instagram",
           "title": "Ikuti @{h}, sukai dan komentari postingan terbaru",
           "body": "Buka profilnya, ketuk Ikuti, sukai postingan terbaru, dan tinggalkan komentar. Lalu kembali ke sini untuk melanjutkan.",
           "cta": "Ikuti @{h} di Instagram", "done": "Selesai — Lanjutkan →",
           "wait": "Ketuk tombol Instagram di atas terlebih dahulu untuk melanjutkan.", "ok": "Sudah? Ketuk Lanjutkan di bawah ↓"},
    "ms": {"step": "Langkah 1 daripada 2 · Instagram",
           "title": "Ikuti @{h}, suka dan komen hantaran terkini",
           "body": "Buka profil, ketik Ikuti, suka hantaran terbaharu dan tinggalkan komen. Kemudian kembali ke sini untuk meneruskan.",
           "cta": "Ikuti @{h} di Instagram", "done": "Selesai — Teruskan →",
           "wait": "Ketik butang Instagram di atas dahulu untuk meneruskan.", "ok": "Sudah? Ketik Teruskan di bawah ↓"},
    "fil": {"step": "Hakbang 1 ng 2 · Instagram",
            "title": "I-follow si @{h}, i-like at i-comment ang pinakabagong post",
            "body": "Buksan ang profile, i-tap ang Follow, i-like ang pinakabagong post at mag-iwan ng comment. Pagkatapos, bumalik dito para magpatuloy.",
            "cta": "I-follow si @{h} sa Instagram", "done": "Tapos na — Magpatuloy →",
            "wait": "I-tap muna ang Instagram button sa itaas para magpatuloy.", "ok": "Tapos na? I-tap ang Magpatuloy sa ibaba ↓"},
    "vi": {"step": "Bước 1/2 · Instagram",
           "title": "Theo dõi @{h}, thích và bình luận bài viết mới nhất",
           "body": "Mở trang cá nhân, nhấn Theo dõi, thích bài viết mới nhất và để lại bình luận. Sau đó quay lại đây để tiếp tục.",
           "cta": "Theo dõi @{h} trên Instagram", "done": "Xong — Tiếp tục →",
           "wait": "Hãy nhấn nút Instagram ở trên trước để tiếp tục.", "ok": "Xong chưa? Nhấn Tiếp tục bên dưới ↓"},
    "th": {"step": "ขั้นตอนที่ 1 จาก 2 · Instagram",
           "title": "ติดตาม @{h} แล้วกดถูกใจและแสดงความคิดเห็นในโพสต์ล่าสุด",
           "body": "เปิดโปรไฟล์ แตะติดตาม กดถูกใจโพสต์ล่าสุดและแสดงความคิดเห็น จากนั้นกลับมาที่นี่เพื่อดำเนินการต่อ",
           "cta": "ติดตาม @{h} บน Instagram", "done": "เสร็จแล้ว — ดำเนินการต่อ →",
           "wait": "แตะปุ่ม Instagram ด้านบนก่อนเพื่อดำเนินการต่อ", "ok": "เสร็จแล้ว? แตะดำเนินการต่อด้านล่าง ↓"},
    "ja": {"step": "ステップ 1/2 · Instagram",
           "title": "@{h} をフォローして、最新の投稿にいいねとコメントをしてください",
           "body": "プロフィールを開いてフォローをタップし、最新の投稿にいいねしてコメントを残してください。その後、ここに戻って続行します。",
           "cta": "Instagramで @{h} をフォロー", "done": "完了 — 続行 →",
           "wait": "続行するには、まず上の Instagram ボタンをタップしてください。", "ok": "完了しましたか？下の「続行」をタップ ↓"},
    "ko": {"step": "1/2단계 · Instagram",
           "title": "@{h}님을 팔로우하고 최신 게시물에 좋아요와 댓글을 남겨 주세요",
           "body": "프로필을 열고 팔로우를 누른 뒤 최신 게시물에 좋아요를 누르고 댓글을 남겨 주세요. 그런 다음 여기로 돌아와 계속하세요.",
           "cta": "Instagram에서 @{h} 팔로우", "done": "완료 — 계속 →",
           "wait": "계속하려면 먼저 위의 Instagram 버튼을 누르세요.", "ok": "완료하셨나요? 아래 계속을 누르세요 ↓"},
    "zh": {"step": "第 1 步，共 2 步 · Instagram",
           "title": "关注 @{h}，为最新帖子点赞并评论",
           "body": "打开主页，点击关注，为最新帖子点赞并留下评论。然后回到这里继续。",
           "cta": "在 Instagram 上关注 @{h}", "done": "完成 — 继续 →",
           "wait": "请先点击上方的 Instagram 按钮才能继续。", "ok": "完成了吗？点击下方的继续 ↓"},
    "zh-tw": {"step": "第 1 步，共 2 步 · Instagram",
              "title": "追蹤 @{h}，對最新貼文按讚並留言",
              "body": "打開個人檔案，點擊追蹤，對最新貼文按讚並留言。然後回到這裡繼續。",
              "cta": "在 Instagram 上追蹤 @{h}", "done": "完成 — 繼續 →",
              "wait": "請先點擊上方的 Instagram 按鈕才能繼續。", "ok": "完成了嗎？點擊下方的繼續 ↓"},
    "sw": {"step": "Hatua ya 1 kati ya 2 · Instagram",
           "title": "Mfuate @{h}, penda na utoe maoni kwenye chapisho la hivi karibuni",
           "body": "Fungua wasifu, gusa Fuata, penda chapisho la hivi karibuni na uache maoni. Kisha rudi hapa ili kuendelea.",
           "cta": "Mfuate @{h} kwenye Instagram", "done": "Nimemaliza — Endelea →",
           "wait": "Gusa kwanza kitufe cha Instagram hapo juu ili kuendelea.", "ok": "Umemaliza? Gusa Endelea hapa chini ↓"},
}
# navigator dil kodu → STRINGS anahtarı (tl = fil; zh-hk/zh-hant = geleneksel)
ALIASES = {"tl": "fil", "zh-hk": "zh-tw", "zh-mo": "zh-tw", "zh-hant": "zh-tw", "in": "id"}

_HANDLE_RE = re.compile(r"instagram\.com/([A-Za-z0-9._]{1,30})/?(?:[?#].*)?$", re.I)


def instagram_handle(url: str) -> str:
    """https://instagram.com/<handle> → handle; profil URL'si değilse ''."""
    m = _HANDLE_RE.search((url or "").strip())
    if not m or m.group(1).lower() in {"p", "reel", "reels", "explore", "stories", "tv"}:
        return ""
    return m.group(1)


def strings_for(handle: str, platform: str = "instagram") -> dict:
    """Her dil için {h} doldurulmuş metinler (platform: instagram | tiktok)."""
    table = STRINGS_BY_PLATFORM.get(platform, STRINGS)
    return {lang: {k: v.replace("{h}", handle) for k, v in d.items()} for lang, d in table.items()}


# ── TikTok gate (owner 2026-11-04: "tiktok template'i de; like, follow, view, comment") ──
# step/done/ok Instagram'la aynı yapıda (step'te platform adı değişir); title/body/cta/wait
# TikTok'a özgü: profil → takip → en yeni videoyu izle, beğen, yorum yap.
_TIKTOK = {
    "en": ("Follow @{h}, then watch, like and comment on the latest video",
           "Open the profile, tap Follow, watch the newest video, like it and leave a comment. Then come back here to continue.",
           "Follow @{h} on TikTok", "Tap the TikTok button above first to continue."),
    "tr": ("@{h} hesabını takip et, son videoyu izle, beğen ve yorum yap",
           "Profili aç, Takip et'e dokun, en yeni videoyu izle, beğen ve yorum bırak. Sonra devam etmek için buraya dön.",
           "TikTok'ta @{h} hesabını takip et", "Devam etmek için önce yukarıdaki TikTok butonuna dokun."),
    "es": ("Sigue a @{h}, mira, dale me gusta y comenta el último video",
           "Abre el perfil, toca Seguir, mira el video más reciente, dale me gusta y deja un comentario. Luego vuelve aquí para continuar.",
           "Seguir a @{h} en TikTok", "Primero toca el botón de TikTok de arriba para continuar."),
    "pt": ("Siga @{h}, assista, curta e comente o vídeo mais recente",
           "Abra o perfil, toque em Seguir, assista ao vídeo mais recente, curta e deixe um comentário. Depois volte aqui para continuar.",
           "Seguir @{h} no TikTok", "Toque primeiro no botão do TikTok acima para continuar."),
    "fr": ("Abonnez-vous à @{h}, puis regardez, aimez et commentez la dernière vidéo",
           "Ouvrez le profil, appuyez sur S'abonner, regardez la vidéo la plus récente, aimez-la et laissez un commentaire. Revenez ensuite ici pour continuer.",
           "Suivre @{h} sur TikTok", "Appuyez d'abord sur le bouton TikTok ci-dessus pour continuer."),
    "de": ("Folge @{h}, schau, like und kommentiere das neueste Video",
           "Öffne das Profil, tippe auf Folgen, schau dir das neueste Video an, like es und hinterlasse einen Kommentar. Komm dann hierher zurück, um fortzufahren.",
           "@{h} auf TikTok folgen", "Tippe zuerst oben auf den TikTok-Button, um fortzufahren."),
    "it": ("Segui @{h}, guarda, metti mi piace e commenta l'ultimo video",
           "Apri il profilo, tocca Segui, guarda il video più recente, metti mi piace e lascia un commento. Poi torna qui per continuare.",
           "Segui @{h} su TikTok", "Tocca prima il pulsante TikTok qui sopra per continuare."),
    "nl": ("Volg @{h}, bekijk, like en reageer op de nieuwste video",
           "Open het profiel, tik op Volgen, bekijk de nieuwste video, like hem en laat een reactie achter. Kom daarna hier terug om verder te gaan.",
           "Volg @{h} op TikTok", "Tik eerst op de TikTok-knop hierboven om verder te gaan."),
    "pl": ("Obserwuj @{h}, obejrzyj, polub i skomentuj najnowszy film",
           "Otwórz profil, kliknij Obserwuj, obejrzyj najnowszy film, polub go i zostaw komentarz. Potem wróć tutaj, aby kontynuować.",
           "Obserwuj @{h} na TikToku", "Najpierw kliknij przycisk TikTok powyżej, aby kontynuować."),
    "ro": ("Urmărește @{h}, vizionează, apreciază și comentează cel mai recent videoclip",
           "Deschide profilul, atinge Urmărește, vizionează cel mai recent videoclip, apreciază-l și lasă un comentariu. Apoi revino aici pentru a continua.",
           "Urmărește @{h} pe TikTok", "Atinge mai întâi butonul TikTok de mai sus pentru a continua."),
    "ru": ("Подпишитесь на @{h}, посмотрите, лайкните и прокомментируйте последнее видео",
           "Откройте профиль, нажмите «Подписаться», посмотрите новое видео, поставьте лайк и оставьте комментарий. Затем вернитесь сюда, чтобы продолжить.",
           "Подписаться на @{h} в TikTok", "Сначала нажмите кнопку TikTok выше, чтобы продолжить."),
    "uk": ("Підпишіться на @{h}, перегляньте, вподобайте й прокоментуйте останнє відео",
           "Відкрийте профіль, натисніть «Стежити», перегляньте нове відео, поставте лайк і залиште коментар. Потім поверніться сюди, щоб продовжити.",
           "Стежити за @{h} у TikTok", "Спочатку натисніть кнопку TikTok вище, щоб продовжити."),
    "ar": ("تابِع ‎@{h}‎ ثم شاهد آخر فيديو وأعجب به واترك تعليقًا",
           "افتح الملف الشخصي، واضغط متابعة، وشاهد أحدث فيديو، وأعجب به واترك تعليقًا. ثم عُد إلى هنا للمتابعة.",
           "تابِع ‎@{h}‎ على TikTok", "اضغط أولاً على زر TikTok بالأعلى للمتابعة."),
    "fa": ("‎@{h}‎ را دنبال کنید، آخرین ویدیو را ببینید، لایک کنید و کامنت بگذارید",
           "پروفایل را باز کنید، روی دنبال کردن بزنید، جدیدترین ویدیو را ببینید، لایک کنید و کامنت بگذارید. سپس برای ادامه به اینجا برگردید.",
           "‎@{h}‎ را در TikTok دنبال کنید", "برای ادامه، ابتدا روی دکمه TikTok در بالا بزنید."),
    "ur": ("‎@{h}‎ کو فالو کریں، تازہ ترین ویڈیو دیکھیں، لائک کریں اور کمنٹ کریں",
           "پروفائل کھولیں، فالو پر ٹیپ کریں، تازہ ترین ویڈیو دیکھیں، لائک کریں اور کمنٹ کریں۔ پھر جاری رکھنے کے لیے یہاں واپس آئیں۔",
           "TikTok پر ‎@{h}‎ کو فالو کریں", "جاری رکھنے کے لیے پہلے اوپر TikTok بٹن پر ٹیپ کریں۔"),
    "hi": ("@{h} को फ़ॉलो करें, नया वीडियो देखें, लाइक करें और कमेंट करें",
           "प्रोफ़ाइल खोलें, फ़ॉलो पर टैप करें, सबसे नया वीडियो देखें, लाइक करें और कमेंट करें। फिर आगे बढ़ने के लिए यहाँ लौटें।",
           "TikTok पर @{h} को फ़ॉलो करें", "आगे बढ़ने के लिए पहले ऊपर TikTok बटन पर टैप करें।"),
    "bn": ("@{h} কে ফলো করুন, সর্বশেষ ভিডিও দেখুন, লাইক ও কমেন্ট করুন",
           "প্রোফাইল খুলুন, ফলো ট্যাপ করুন, সর্বশেষ ভিডিও দেখুন, লাইক দিন ও কমেন্ট করুন। তারপর চালিয়ে যেতে এখানে ফিরে আসুন।",
           "TikTok-এ @{h} কে ফলো করুন", "চালিয়ে যেতে প্রথমে উপরের TikTok বোতামে ট্যাপ করুন।"),
    "id": ("Ikuti @{h}, tonton, sukai dan komentari video terbaru",
           "Buka profil, ketuk Ikuti, tonton video terbaru, sukai dan tinggalkan komentar. Lalu kembali ke sini untuk melanjutkan.",
           "Ikuti @{h} di TikTok", "Ketuk tombol TikTok di atas terlebih dahulu untuk melanjutkan."),
    "ms": ("Ikuti @{h}, tonton, suka dan komen video terkini",
           "Buka profil, ketik Ikuti, tonton video terkini, sukakannya dan tinggalkan komen. Kemudian kembali ke sini untuk meneruskan.",
           "Ikuti @{h} di TikTok", "Ketik butang TikTok di atas dahulu untuk meneruskan."),
    "fil": ("I-follow si @{h}, panoorin, i-like at i-comment ang pinakabagong video",
            "Buksan ang profile, i-tap ang Follow, panoorin ang pinakabagong video, i-like ito at mag-iwan ng comment. Pagkatapos ay bumalik dito para magpatuloy.",
            "I-follow si @{h} sa TikTok", "I-tap muna ang TikTok button sa itaas para magpatuloy."),
    "vi": ("Theo dõi @{h}, xem, thích và bình luận video mới nhất",
           "Mở trang cá nhân, nhấn Follow, xem video mới nhất, thả tim và để lại bình luận. Sau đó quay lại đây để tiếp tục.",
           "Theo dõi @{h} trên TikTok", "Hãy nhấn nút TikTok phía trên trước để tiếp tục."),
    "th": ("ติดตาม @{h} แล้วดู กดถูกใจ และแสดงความคิดเห็นในวิดีโอล่าสุด",
           "เปิดโปรไฟล์ แตะติดตาม ดูวิดีโอล่าสุด กดถูกใจและแสดงความคิดเห็น จากนั้นกลับมาที่นี่เพื่อดำเนินการต่อ",
           "ติดตาม @{h} บน TikTok", "แตะปุ่ม TikTok ด้านบนก่อนเพื่อดำเนินการต่อ"),
    "ja": ("@{h} をフォローして、最新の動画を見て、いいねとコメントをしてください",
           "プロフィールを開いてフォローをタップし、最新の動画を見て、いいねとコメントをしてください。その後ここに戻って続行してください。",
           "TikTok で @{h} をフォロー", "続行するには、まず上の TikTok ボタンをタップしてください。"),
    "ko": ("@{h}님을 팔로우하고 최신 영상을 보고 좋아요와 댓글을 남겨 주세요",
           "프로필을 열고 팔로우를 누른 뒤, 최신 영상을 보고 좋아요와 댓글을 남겨 주세요. 그런 다음 여기로 돌아와 계속하세요.",
           "TikTok에서 @{h} 팔로우", "계속하려면 먼저 위의 TikTok 버튼을 누르세요."),
    "zh": ("关注 @{h}，观看最新视频并点赞、评论",
           "打开主页，点击关注，观看最新视频，点赞并留下评论。然后回到这里继续。",
           "在 TikTok 上关注 @{h}", "请先点击上方的 TikTok 按钮才能继续。"),
    "zh-tw": ("追蹤 @{h}，觀看最新影片並按讚、留言",
              "打開個人檔案，點擊追蹤，觀看最新影片，按讚並留言。然後回到這裡繼續。",
              "在 TikTok 上追蹤 @{h}", "請先點擊上方的 TikTok 按鈕才能繼續。"),
    "sw": ("Mfuate @{h}, tazama, penda na utoe maoni kwenye video ya hivi karibuni",
           "Fungua wasifu, gusa Fuata, tazama video ya hivi karibuni, ipende na uache maoni. Kisha rudi hapa ili kuendelea.",
           "Mfuate @{h} kwenye TikTok", "Gusa kwanza kitufe cha TikTok hapo juu ili kuendelea."),
}
TIKTOK_STRINGS = {
    lang: {"step": STRINGS[lang]["step"].replace("Instagram", "TikTok"),
           "title": t, "body": b, "cta": c, "wait": w,
           "done": STRINGS[lang]["done"], "ok": STRINGS[lang]["ok"]}
    for lang, (t, b, c, w) in _TIKTOK.items()
}
# ── Kullanıcı adı alanı (owner 2026-11-27: önce isteğe bağlı, aynı gece ZORUNLU: "yazmadan buton açılmasın") ──
# {p} = platform adı, {h} = kampanya hesabı. uname = placeholder, unote = altındaki küçük not,
# uneed = Follow'a bastı ama ad yazmadı → ipucu. Ad doğrulanmasa da akış geçer; onay payı yalnız doğrulanmış ada
# (api/services/promoted_market.py), kanıt yalnız doğrulanmış ad (gateway/promoted_handles.py).
_USERNAME = {
    "en": ("Your {p} username", "Shared only with @{h} to confirm your follow.", "Type your {p} username above to continue."),
    "tr": ("{p} kullanıcı adın", "Yalnızca takibini doğrulamak için @{h} ile paylaşılır.", "Devam etmek için yukarıya {p} kullanıcı adını yaz."),
    "es": ("Tu usuario de {p}", "Solo se comparte con @{h} para confirmar que lo sigues.", "Escribe tu usuario de {p} arriba para continuar."),
    "pt": ("Seu usuário do {p}", "Compartilhado só com @{h} para confirmar que você seguiu.", "Digite seu usuário do {p} acima para continuar."),
    "fr": ("Votre nom d'utilisateur {p}", "Partagé uniquement avec @{h} pour confirmer votre abonnement.", "Saisissez votre nom d'utilisateur {p} ci-dessus pour continuer."),
    "de": ("Dein {p}-Benutzername", "Wird nur mit @{h} geteilt, um dein Folgen zu bestätigen.", "Gib oben deinen {p}-Benutzernamen ein, um fortzufahren."),
    "it": ("Il tuo nome utente {p}", "Condiviso solo con @{h} per confermare che lo segui.", "Scrivi qui sopra il tuo nome utente {p} per continuare."),
    "nl": ("Je {p}-gebruikersnaam", "Alleen gedeeld met @{h} om je volgen te bevestigen.", "Vul hierboven je {p}-gebruikersnaam in om verder te gaan."),
    "pl": ("Twoja nazwa użytkownika {p}", "Udostępniana tylko @{h}, aby potwierdzić obserwowanie.", "Wpisz powyżej swoją nazwę użytkownika {p}, aby kontynuować."),
    "ro": ("Numele tău de utilizator {p}", "Trimis doar către @{h} pentru a confirma urmărirea.", "Scrie mai sus numele tău de utilizator {p} pentru a continua."),
    "ru": ("Ваш логин в {p}", "Передаётся только @{h} для подтверждения подписки.", "Чтобы продолжить, введите выше свой логин в {p}."),
    "uk": ("Ваш логін в {p}", "Передається лише @{h} для підтвердження підписки.", "Щоб продовжити, введіть вище свій логін в {p}."),
    "ar": ("اسم المستخدم في {p}", "يُشارك فقط مع @{h} لتأكيد متابعتك.", "اكتب اسم المستخدم في {p} بالأعلى للمتابعة."),
    "fa": ("نام کاربری {p} شما", "فقط با @{h} برای تأیید دنبال‌کردن شما به اشتراک گذاشته می‌شود.", "برای ادامه، نام کاربری {p} خود را در بالا بنویسید."),
    "ur": ("آپ کا {p} یوزرنیم", "صرف @{h} کے ساتھ آپ کی فالو کی تصدیق کے لیے شیئر ہوتا ہے۔", "جاری رکھنے کے لیے اوپر اپنا {p} یوزرنیم لکھیں۔"),
    "hi": ("आपका {p} यूज़रनेम", "केवल @{h} के साथ आपका फ़ॉलो पुष्टि करने के लिए साझा किया जाता है।", "आगे बढ़ने के लिए ऊपर अपना {p} यूज़रनेम लिखें।"),
    "bn": ("আপনার {p} ইউজারনেম", "শুধু আপনার ফলো নিশ্চিত করতে @{h}-এর সঙ্গে শেয়ার করা হয়।", "চালিয়ে যেতে উপরে আপনার {p} ইউজারনেম লিখুন।"),
    "id": ("Username {p} kamu", "Hanya dibagikan ke @{h} untuk memastikan kamu sudah follow.", "Tulis username {p} kamu di atas untuk melanjutkan."),
    "ms": ("Nama pengguna {p} anda", "Dikongsi hanya dengan @{h} untuk mengesahkan anda mengikuti.", "Tulis nama pengguna {p} anda di atas untuk meneruskan."),
    "fil": ("Ang {p} username mo", "Ibabahagi lang kay @{h} para makumpirma ang pag-follow mo.", "Isulat ang {p} username mo sa itaas para magpatuloy."),
    "vi": ("Tên người dùng {p} của bạn", "Chỉ chia sẻ với @{h} để xác nhận bạn đã theo dõi.", "Nhập tên người dùng {p} của bạn ở trên để tiếp tục."),
    "th": ("ชื่อผู้ใช้ {p} ของคุณ", "แชร์ให้ @{h} เท่านั้นเพื่อยืนยันการติดตามของคุณ", "พิมพ์ชื่อผู้ใช้ {p} ของคุณด้านบนเพื่อดำเนินการต่อ"),
    "ja": ("あなたの{p}ユーザー名", "フォローの確認のため @{h} にのみ共有されます。", "続行するには、上に{p}のユーザー名を入力してください。"),
    "ko": ("내 {p} 사용자 이름", "팔로우 확인을 위해 @{h}에게만 공유됩니다.", "계속하려면 위에 {p} 사용자 이름을 입력하세요."),
    "zh": ("你的 {p} 用户名", "仅与 @{h} 共享，用于确认你的关注。", "请在上方输入你的 {p} 用户名以继续。"),
    "zh-tw": ("你的 {p} 使用者名稱", "僅與 @{h} 分享，用於確認你的追蹤。", "請在上方輸入你的 {p} 使用者名稱以繼續。"),
    "sw": ("Jina lako la mtumiaji la {p}", "Linashirikiwa na @{h} tu ili kuthibitisha kuwa umemfuata.", "Andika jina lako la mtumiaji la {p} hapo juu ili kuendelea."),
}


def _with_username(table: dict, platform_label: str) -> dict:
    out = {}
    for lang, d in table.items():
        ph, note, need = _USERNAME.get(lang, _USERNAME["en"])
        out[lang] = {**d, "uname": ph.replace("{p}", platform_label), "unote": note,
                     "uneed": need.replace("{p}", platform_label)}
    return out


STRINGS = _with_username(STRINGS, "Instagram")
TIKTOK_STRINGS = _with_username(TIKTOK_STRINGS, "TikTok")


# ── YouTube gate (owner 2026-11-08: "youtube kampanyaları da gelecek") ──
# Kanal → abone ol → en yeni videoyu izle, beğen, yorum yap. step/done/ok Instagram'la aynı yapıda.
_YOUTUBE = {
    "en": ("Subscribe to @{h}, then watch, like and comment on the latest video",
           "Open the channel, tap Subscribe, watch the newest video, like it and leave a comment. Then come back here to continue.",
           "Subscribe to @{h} on YouTube", "Tap the YouTube button above first to continue."),
    "tr": ("@{h} kanalına abone ol, son videoyu izle, beğen ve yorum yap",
           "Kanalı aç, Abone ol'a dokun, en yeni videoyu izle, beğen ve bir yorum bırak. Sonra devam etmek için buraya geri dön.",
           "YouTube'da @{h} kanalına abone ol", "Devam etmek için önce yukarıdaki YouTube butonuna dokun."),
    "es": ("Suscríbete a @{h}, luego mira, dale me gusta y comenta el último video",
           "Abre el canal, toca Suscribirse, mira el video más reciente, dale me gusta y deja un comentario. Luego vuelve aquí para continuar.",
           "Suscríbete a @{h} en YouTube", "Primero toca el botón de YouTube de arriba para continuar."),
    "pt": ("Inscreva-se em @{h}, depois assista, curta e comente o vídeo mais recente",
           "Abra o canal, toque em Inscrever-se, assista ao vídeo mais recente, curta e deixe um comentário. Depois volte aqui para continuar.",
           "Inscreva-se em @{h} no YouTube", "Toque primeiro no botão do YouTube acima para continuar."),
    "fr": ("Abonnez-vous à @{h}, puis regardez, aimez et commentez la dernière vidéo",
           "Ouvrez la chaîne, appuyez sur S'abonner, regardez la vidéo la plus récente, aimez-la et laissez un commentaire. Revenez ensuite ici pour continuer.",
           "S'abonner à @{h} sur YouTube", "Appuyez d'abord sur le bouton YouTube ci-dessus pour continuer."),
    "de": ("Abonniere @{h}, schau, like und kommentiere das neueste Video",
           "Öffne den Kanal, tippe auf Abonnieren, schau das neueste Video, like es und hinterlasse einen Kommentar. Komm dann hierher zurück, um fortzufahren.",
           "@{h} auf YouTube abonnieren", "Tippe zuerst oben auf den YouTube-Button, um fortzufahren."),
    "it": ("Iscriviti a @{h}, poi guarda, metti mi piace e commenta l'ultimo video",
           "Apri il canale, tocca Iscriviti, guarda il video più recente, metti mi piace e lascia un commento. Poi torna qui per continuare.",
           "Iscriviti a @{h} su YouTube", "Tocca prima il pulsante YouTube qui sopra per continuare."),
    "nl": ("Abonneer op @{h}, bekijk, like en reageer op de nieuwste video",
           "Open het kanaal, tik op Abonneren, bekijk de nieuwste video, like hem en laat een reactie achter. Kom daarna hier terug om verder te gaan.",
           "Abonneer op @{h} op YouTube", "Tik eerst op de YouTube-knop hierboven om verder te gaan."),
    "pl": ("Subskrybuj @{h}, obejrzyj, polub i skomentuj najnowszy film",
           "Otwórz kanał, kliknij Subskrybuj, obejrzyj najnowszy film, polub go i zostaw komentarz. Potem wróć tutaj, aby kontynuować.",
           "Subskrybuj @{h} na YouTube", "Najpierw kliknij przycisk YouTube powyżej, aby kontynuować."),
    "ro": ("Abonează-te la @{h}, apoi urmărește, apreciază și comentează cel mai nou videoclip",
           "Deschide canalul, atinge Abonează-te, urmărește cel mai nou videoclip, apreciază-l și lasă un comentariu. Apoi revino aici pentru a continua.",
           "Abonează-te la @{h} pe YouTube", "Atinge mai întâi butonul YouTube de mai sus pentru a continua."),
    "ru": ("Подпишитесь на @{h}, посмотрите, лайкните и прокомментируйте последнее видео",
           "Откройте канал, нажмите «Подписаться», посмотрите самое новое видео, поставьте лайк и оставьте комментарий. Затем вернитесь сюда, чтобы продолжить.",
           "Подписаться на @{h} на YouTube", "Сначала нажмите кнопку YouTube выше, чтобы продолжить."),
    "uk": ("Підпишіться на @{h}, перегляньте, вподобайте й прокоментуйте останнє відео",
           "Відкрийте канал, натисніть «Підписатися», перегляньте найновіше відео, вподобайте його й залиште коментар. Потім поверніться сюди, щоб продовжити.",
           "Підписатися на @{h} на YouTube", "Спочатку натисніть кнопку YouTube вище, щоб продовжити."),
    "ar": ("اشترك في ‎@{h}‎ ثم شاهد أحدث فيديو وأعجب به وعلّق عليه",
           "افتح القناة واضغط على اشتراك وشاهد أحدث فيديو وأعجب به واترك تعليقًا. ثم عد إلى هنا للمتابعة.",
           "اشترك في ‎@{h}‎ على YouTube", "اضغط أولاً على زر YouTube بالأعلى للمتابعة."),
    "fa": ("در ‎@{h}‎ مشترک شوید، سپس جدیدترین ویدیو را ببینید، لایک کنید و نظر بگذارید",
           "کانال را باز کنید، روی Subscribe بزنید، جدیدترین ویدیو را ببینید، لایک کنید و یک نظر بگذارید. سپس برای ادامه به اینجا برگردید.",
           "در YouTube مشترک ‎@{h}‎ شوید", "برای ادامه، ابتدا روی دکمه YouTube در بالا بزنید."),
    "ur": ("‎@{h}‎ کو سبسکرائب کریں، پھر تازہ ترین ویڈیو دیکھیں، لائک کریں اور تبصرہ کریں",
           "چینل کھولیں، سبسکرائب پر ٹیپ کریں، تازہ ترین ویڈیو دیکھیں، اسے لائک کریں اور تبصرہ کریں۔ پھر جاری رکھنے کے لیے یہاں واپس آئیں۔",
           "YouTube پر ‎@{h}‎ کو سبسکرائب کریں", "جاری رکھنے کے لیے پہلے اوپر YouTube بٹن پر ٹیپ کریں۔"),
    "hi": ("@{h} को सब्सक्राइब करें, फिर नया वीडियो देखें, लाइक करें और कमेंट करें",
           "चैनल खोलें, सब्सक्राइब पर टैप करें, सबसे नया वीडियो देखें, उसे लाइक करें और कमेंट करें। फिर आगे बढ़ने के लिए यहाँ वापस आएँ।",
           "YouTube पर @{h} को सब्सक्राइब करें", "आगे बढ़ने के लिए पहले ऊपर YouTube बटन पर टैप करें।"),
    "bn": ("@{h} সাবস্ক্রাইব করুন, তারপর সর্বশেষ ভিডিও দেখুন, লাইক ও কমেন্ট করুন",
           "চ্যানেল খুলুন, সাবস্ক্রাইবে ট্যাপ করুন, সর্বশেষ ভিডিও দেখুন, লাইক দিন এবং একটি কমেন্ট করুন। তারপর চালিয়ে যেতে এখানে ফিরে আসুন।",
           "YouTube-এ @{h} সাবস্ক্রাইব করুন", "চালিয়ে যেতে প্রথমে উপরের YouTube বোতামে ট্যাপ করুন।"),
    "id": ("Subscribe @{h}, lalu tonton, sukai, dan komentari video terbaru",
           "Buka channel, ketuk Subscribe, tonton video terbaru, sukai, dan tinggalkan komentar. Lalu kembali ke sini untuk melanjutkan.",
           "Subscribe @{h} di YouTube", "Ketuk tombol YouTube di atas terlebih dahulu untuk melanjutkan."),
    "ms": ("Langgan @{h}, kemudian tonton, suka dan komen video terkini",
           "Buka saluran, ketik Langgan, tonton video terbaharu, sukainya dan tinggalkan komen. Kemudian kembali ke sini untuk meneruskan.",
           "Langgan @{h} di YouTube", "Ketik butang YouTube di atas dahulu untuk meneruskan."),
    "fil": ("Mag-subscribe kay @{h}, pagkatapos ay panoorin, i-like at i-comment ang pinakabagong video",
            "Buksan ang channel, i-tap ang Subscribe, panoorin ang pinakabagong video, i-like ito at mag-iwan ng comment. Pagkatapos ay bumalik dito para magpatuloy.",
            "Mag-subscribe kay @{h} sa YouTube", "I-tap muna ang YouTube button sa itaas para magpatuloy."),
    "vi": ("Đăng ký @{h}, rồi xem, thích và bình luận video mới nhất",
           "Mở kênh, nhấn Đăng ký, xem video mới nhất, thích và để lại bình luận. Sau đó quay lại đây để tiếp tục.",
           "Đăng ký @{h} trên YouTube", "Hãy nhấn nút YouTube phía trên trước để tiếp tục."),
    "th": ("กดติดตาม @{h} แล้วดู กดถูกใจ และแสดงความคิดเห็นในวิดีโอล่าสุด",
           "เปิดช่อง แตะติดตาม ดูวิดีโอล่าสุด กดถูกใจ และแสดงความคิดเห็น จากนั้นกลับมาที่นี่เพื่อดำเนินการต่อ",
           "กดติดตาม @{h} บน YouTube", "แตะปุ่ม YouTube ด้านบนก่อนเพื่อดำเนินการต่อ"),
    "ja": ("@{h} をチャンネル登録し、最新の動画を見て高評価とコメントをしよう",
           "チャンネルを開いて「登録」をタップし、最新の動画を見て高評価し、コメントを残してください。その後ここに戻って続行してください。",
           "YouTube で @{h} をチャンネル登録", "続行するには、まず上の YouTube ボタンをタップしてください。"),
    "ko": ("@{h} 채널을 구독하고 최신 동영상을 보고 좋아요와 댓글을 남기세요",
           "채널을 열고 구독을 누른 뒤 최신 동영상을 보고 좋아요를 누르고 댓글을 남기세요. 그런 다음 여기로 돌아와 계속하세요.",
           "YouTube에서 @{h} 구독", "계속하려면 먼저 위의 YouTube 버튼을 누르세요."),
    "zh": ("订阅 @{h}，然后观看最新视频、点赞并评论",
           "打开频道，点击订阅，观看最新视频，点赞并留言。然后回到这里继续。",
           "在 YouTube 上订阅 @{h}", "请先点击上方的 YouTube 按钮才能继续。"),
    "zh-tw": ("訂閱 @{h}，然後觀看最新影片、按讚並留言",
              "打開頻道，點擊訂閱，觀看最新影片，按讚並留言。然後回到這裡繼續。",
              "在 YouTube 上訂閱 @{h}", "請先點擊上方的 YouTube 按鈕才能繼續。"),
    "sw": ("Jisajili kwa @{h}, kisha tazama, penda na utoe maoni kwenye video ya hivi karibuni",
           "Fungua chaneli, gusa Jisajili, tazama video ya hivi karibuni, ipende na uache maoni. Kisha rudi hapa ili kuendelea.",
           "Jisajili kwa @{h} kwenye YouTube", "Gusa kwanza kitufe cha YouTube hapo juu ili kuendelea."),
}
YOUTUBE_STRINGS = {
    lang: {"step": STRINGS[lang]["step"].replace("Instagram", "YouTube"),
           "title": t, "body": b, "cta": c, "wait": w,
           "done": STRINGS[lang]["done"], "ok": STRINGS[lang]["ok"]}
    for lang, (t, b, c, w) in _YOUTUBE.items()
}
# Video kampanyası (owner 2026-11-08: "direkt bir videoyu biraz izleyin, likelayın, yorumlayın; başta
# subscribe"): başlık + açıklama farklı, buton/ipucu kanal metniyle aynı.
_YOUTUBE_VIDEO = {
    "en": ("Subscribe to @{h} first, then watch the video, like it and comment",
           "Tap Subscribe first. Then watch the video for at least 30 seconds, like it and leave a comment. Come back here to continue."),
    "tr": ("Önce @{h} kanalına abone ol, sonra videoyu izle, beğen ve yorum yap",
           "Önce Abone ol'a dokun. Sonra videoyu en az 30 saniye izle, beğen ve bir yorum bırak. Devam etmek için buraya geri dön."),
    "es": ("Primero suscríbete a @{h}, luego mira el video, dale me gusta y comenta",
           "Primero toca Suscribirse. Luego mira el video al menos 30 segundos, dale me gusta y deja un comentario. Vuelve aquí para continuar."),
    "pt": ("Primeiro inscreva-se em @{h}, depois assista ao vídeo, curta e comente",
           "Primeiro toque em Inscrever-se. Depois assista ao vídeo por pelo menos 30 segundos, curta e deixe um comentário. Volte aqui para continuar."),
    "fr": ("Abonnez-vous d'abord à @{h}, puis regardez la vidéo, aimez-la et commentez",
           "Appuyez d'abord sur S'abonner. Regardez ensuite la vidéo au moins 30 secondes, aimez-la et laissez un commentaire. Revenez ici pour continuer."),
    "de": ("Abonniere zuerst @{h}, dann schau das Video, like es und kommentiere",
           "Tippe zuerst auf Abonnieren. Schau dann das Video mindestens 30 Sekunden, like es und hinterlasse einen Kommentar. Komm hierher zurück, um fortzufahren."),
    "it": ("Prima iscriviti a @{h}, poi guarda il video, metti mi piace e commenta",
           "Tocca prima Iscriviti. Poi guarda il video per almeno 30 secondi, metti mi piace e lascia un commento. Torna qui per continuare."),
    "nl": ("Abonneer eerst op @{h}, bekijk dan de video, like hem en reageer",
           "Tik eerst op Abonneren. Bekijk daarna de video minstens 30 seconden, like hem en laat een reactie achter. Kom hier terug om verder te gaan."),
    "pl": ("Najpierw subskrybuj @{h}, potem obejrzyj film, polub go i skomentuj",
           "Najpierw kliknij Subskrybuj. Potem oglądaj film przez co najmniej 30 sekund, polub go i zostaw komentarz. Wróć tutaj, aby kontynuować."),
    "ro": ("Abonează-te mai întâi la @{h}, apoi urmărește videoclipul, apreciază-l și comentează",
           "Atinge mai întâi Abonează-te. Apoi urmărește videoclipul cel puțin 30 de secunde, apreciază-l și lasă un comentariu. Revino aici pentru a continua."),
    "ru": ("Сначала подпишитесь на @{h}, затем посмотрите видео, лайкните и прокомментируйте",
           "Сначала нажмите «Подписаться». Затем посмотрите видео не менее 30 секунд, поставьте лайк и оставьте комментарий. Вернитесь сюда, чтобы продолжить."),
    "uk": ("Спершу підпишіться на @{h}, потім перегляньте відео, вподобайте й прокоментуйте",
           "Спершу натисніть «Підписатися». Потім дивіться відео щонайменше 30 секунд, вподобайте його й залиште коментар. Поверніться сюди, щоб продовжити."),
    "ar": ("اشترك أولاً في ‎@{h}‎ ثم شاهد الفيديو وأعجب به وعلّق عليه",
           "اضغط على اشتراك أولاً. ثم شاهد الفيديو لمدة 30 ثانية على الأقل وأعجب به واترك تعليقًا. عد إلى هنا للمتابعة."),
    "fa": ("ابتدا در ‎@{h}‎ مشترک شوید، سپس ویدیو را ببینید، لایک کنید و نظر بگذارید",
           "ابتدا روی Subscribe بزنید. سپس ویدیو را حداقل ۳۰ ثانیه ببینید، لایک کنید و یک نظر بگذارید. برای ادامه به اینجا برگردید."),
    "ur": ("پہلے ‎@{h}‎ کو سبسکرائب کریں، پھر ویڈیو دیکھیں، لائک کریں اور تبصرہ کریں",
           "پہلے سبسکرائب پر ٹیپ کریں۔ پھر ویڈیو کم از کم 30 سیکنڈ دیکھیں، اسے لائک کریں اور تبصرہ کریں۔ جاری رکھنے کے لیے یہاں واپس آئیں۔"),
    "hi": ("पहले @{h} को सब्सक्राइब करें, फिर वीडियो देखें, लाइक करें और कमेंट करें",
           "पहले सब्सक्राइब पर टैप करें। फिर वीडियो कम से कम 30 सेकंड देखें, उसे लाइक करें और कमेंट करें। आगे बढ़ने के लिए यहाँ वापस आएँ।"),
    "bn": ("প্রথমে @{h} সাবস্ক্রাইব করুন, তারপর ভিডিওটি দেখুন, লাইক ও কমেন্ট করুন",
           "প্রথমে সাবস্ক্রাইবে ট্যাপ করুন। তারপর ভিডিওটি অন্তত ৩০ সেকেন্ড দেখুন, লাইক দিন এবং একটি কমেন্ট করুন। চালিয়ে যেতে এখানে ফিরে আসুন।"),
    "id": ("Subscribe @{h} dulu, lalu tonton videonya, sukai, dan beri komentar",
           "Ketuk Subscribe dulu. Lalu tonton video minimal 30 detik, sukai, dan tinggalkan komentar. Kembali ke sini untuk melanjutkan."),
    "ms": ("Langgan @{h} dahulu, kemudian tonton video, suka dan komen",
           "Ketik Langgan dahulu. Kemudian tonton video sekurang-kurangnya 30 saat, sukainya dan tinggalkan komen. Kembali ke sini untuk meneruskan."),
    "fil": ("Mag-subscribe muna kay @{h}, pagkatapos ay panoorin ang video, i-like at i-comment",
            "I-tap muna ang Subscribe. Pagkatapos ay panoorin ang video nang hindi bababa sa 30 segundo, i-like ito at mag-iwan ng comment. Bumalik dito para magpatuloy."),
    "vi": ("Hãy đăng ký @{h} trước, rồi xem video, thích và bình luận",
           "Nhấn Đăng ký trước. Sau đó xem video ít nhất 30 giây, thích và để lại bình luận. Quay lại đây để tiếp tục."),
    "th": ("กดติดตาม @{h} ก่อน แล้วดูวิดีโอ กดถูกใจ และแสดงความคิดเห็น",
           "แตะติดตามก่อน จากนั้นดูวิดีโออย่างน้อย 30 วินาที กดถูกใจ และแสดงความคิดเห็น แล้วกลับมาที่นี่เพื่อดำเนินการต่อ"),
    "ja": ("まず @{h} をチャンネル登録し、動画を見て高評価とコメントをしよう",
           "まず「登録」をタップしてください。次に動画を30秒以上見て高評価し、コメントを残してください。その後ここに戻って続行してください。"),
    "ko": ("먼저 @{h} 채널을 구독한 뒤 동영상을 보고 좋아요와 댓글을 남기세요",
           "먼저 구독을 누르세요. 그런 다음 동영상을 30초 이상 보고 좋아요를 누르고 댓글을 남기세요. 여기로 돌아와 계속하세요."),
    "zh": ("先订阅 @{h}，然后观看视频、点赞并评论",
           "请先点击订阅。然后观看视频至少 30 秒，点赞并留言。再回到这里继续。"),
    "zh-tw": ("先訂閱 @{h}，然後觀看影片、按讚並留言",
              "請先點擊訂閱。然後觀看影片至少 30 秒，按讚並留言。再回到這裡繼續。"),
    "sw": ("Jisajili kwanza kwa @{h}, kisha tazama video, ipende na utoe maoni",
           "Gusa Jisajili kwanza. Kisha tazama video kwa angalau sekunde 30, ipende na uache maoni. Rudi hapa ili kuendelea."),
}
YOUTUBE_VIDEO_STRINGS = {lang: {**YOUTUBE_STRINGS[lang], "title": t, "body": b}
                         for lang, (t, b) in _YOUTUBE_VIDEO.items()}
STRINGS_BY_PLATFORM = {"instagram": STRINGS, "tiktok": TIKTOK_STRINGS, "youtube": YOUTUBE_STRINGS,
                       "youtube_video": YOUTUBE_VIDEO_STRINGS}

# Gate'in tanıdığı platformlar (kampanyanın category'si). Diğer category'ler admin metniyle,
# Instagram görünümünde basılır.
LABELS = {"instagram": "Instagram", "tiktok": "TikTok", "youtube": "YouTube"}


def audience_words(platform: str) -> dict:
    """Reklamveren raporunun kelimeleri: Instagram/TikTok'ta takipçi + profil + follow,
    YouTube'da abone + kanal + subscribe."""
    if platform == "youtube":
        one, many, place, act, done = "subscriber", "subscribers", "channel", "subscribe", "I subscribed"
    else:
        one, many, place, act, done = "follower", "followers", "profile", "follow", "I followed"
    return {"one": one, "many": many, "One": one.capitalize(), "Many": many.capitalize(),
            "place": place, "act": act, "Act": act.capitalize(), "done": done}


def platform_of(category) -> str:
    """Kampanya category'si → gate platformu; tanınmayan (eski/özel) category → instagram."""
    category = (category or "").strip().lower()
    return category if category in LABELS else "instagram"


_TT_HANDLE_RE = re.compile(r"tiktok\.com/@([A-Za-z0-9._]{2,24})/?(?:[?#].*)?$", re.I)
# youtube.com/@<handle>[/videos|/shorts|?…] (3-30: harf, rakam, . _ -). /channel/UC… ve /c/… → ''.
_YT_HANDLE_RE = re.compile(r"youtube\.com/@([A-Za-z0-9._-]{3,30})(?:[/?#].*)?$", re.I)


def tiktok_handle(url: str) -> str:
    """https://www.tiktok.com/@<handle> → handle; profil URL'si değilse ''."""
    m = _TT_HANDLE_RE.search((url or "").strip())
    return m.group(1) if m else ""


def youtube_handle(url: str) -> str:
    """https://www.youtube.com/@<handle> → handle; kanal-handle URL'si değilse ''."""
    m = _YT_HANDLE_RE.search((url or "").strip())
    return m.group(1) if m else ""


_YT_VIDEO_RE = re.compile(r"(?:youtube\.com/(?:watch\?(?:[^#]*&)?v=|shorts/|live/|embed/)|youtu\.be/)"
                          r"([A-Za-z0-9_-]{11})(?![A-Za-z0-9_-])", re.I)


def youtube_video_url(url: str) -> str:
    """Video linki → https://www.youtube.com/watch?v=<id> (Shorts: /shorts/<id>); video değilse ''."""
    url = (url or "").strip()
    m = _YT_VIDEO_RE.search(url)
    if not m:
        return ""
    if re.search(r"youtube\.com/shorts/", url, re.I):
        return f"https://www.youtube.com/shorts/{m.group(1)}"
    return f"https://www.youtube.com/watch?v={m.group(1)}"


def handle_for(platform: str, url: str) -> str:
    return {"tiktok": tiktok_handle, "youtube": youtube_handle}.get(platform, instagram_handle)(url)
