# Shaxsiy Moliya va Kunlik Rejalar Telegram Boti

Kirim-chiqimlarni nazorat qilish, qoldiq balansni kuzatish, **Excel (.xlsx)** formatida hisobot yuklab olish hamda **ovozli va yozma kunlik rejalar** (eslatmalar bilan) yuritish uchun Telegram bot.

## Imkoniyatlar

- **Kirim va Chiqim nazorati:**
  - Tugmalar orqali kategoriya tanlab yoki qo'lda kategoriya yozib kirim/chiqim kiritish.
  - Tabiiy summa formatlarini tushunish: `3mln`, `3.5 mln`, `50ming`, `2 500 000`.
  - **Tezkor kiritish:** chatga `+ 3mln Oylik` yoki `- 45ming Tushlik` deb yozish kifoya.
  - **Bitta xabarda bir nechta yozuv:** `oylik 5mln tushdi, 300ming kommunalga, 50ming taksiga` — har biri alohida, to'g'ri turi (kirim/chiqim) va kategoriyasi bilan saqlanadi. `2 ta non`, `15-yanvar`, `soat 18 da` kabi son summa deb olinmaydi.
  - Saqlangan xabar ostida bitta **❌ Bekor qilish** tugmasi: o'sha xabardagi hamma yozuvni o'chiradi (kunlik rejalarda ham xuddi shunday).
  - **Qarz eslatmasi:** `Sardorga 500ming qarz berdim, 15-yanvarda qaytaradi` (yozma yoki ovozda) — bot o'sha kuni (vaqt aytilmasa 10:00 da) «qarzni qaytarib olish kerak» deb eslatadi. `ertaga soat 18 da`, `3 kundan keyin`, `bir haftadan keyin`, `20-sanada`, `juma kuni` ham tushuniladi.
  - **Balans va Hisobot:** bugun, shu oy, oxirgi 30 kun yoki barcha davr kesimida umumiy kirim, chiqim, qoldiq va kategoriyalar ulushi.
- **Excel (.xlsx) eksport:**
  - **Umumiy hisobot** (kirim, chiqim, qoldiq va kategoriyalar bo'yicha foizlar).
  - **Kirim va Chiqimlar** (rangli qatorlar, filtr, `SUM` formulasi).
  - **Kunlik rejalar** (yozma va ovozli rejalar holati).
- **Kunlik rejalar (Ovozli va Yozma):**
  - Istalgan vaqt to'g'ridan-to'g'ri **ovozli xabar (voice)** yoki **audio** yuborib bugungi rejaga qo'shish.
  - Rejalarga eslatma vaqtini belgilash (`14:30`, `ertaga 09:00`, `2026-12-20 09:00`).
  - Eslatma vaqti kelganda bot matn va asl ovozli xabarni qayta yuboradi.
  - *(Ixtiyoriy)* `.env` faylida `OPENAI_API_KEY` ko'rsatilsa, ovozli rejalar avtomatik matnga ham o'giriladi.
- **Ovozni tushunish (Gemini):** `.env` da `GEMINI_API_KEY` bo'lsa, Gemini ovozni eshitib o'zi kirim/chiqim yoki reja ekanini, summani va kategoriyani aniqlaydi. Bitta xabardagi bir nechta summa alohida yoziladi. Model band bo'lsa keyingi modelga o'tadi; Gemini umuman ishlamasa oddiy matnga o'girish + qoidalar ishlaydi.
- **Admin panel:** `.env` da `ADMIN_IDS=<Telegram ID>` yozing, keyin botga `/admin` yuboring:
  - foydalanuvchilar soni (jami, bugun, 7 kunda yangi va faol);
  - **📢 Hammaga xabar yuborish** — matn, rasm, video yoki ovozli xabar, tasdiqlagandan keyin barcha userlarga boradi va hisobot keladi.
- **Yangi userlar kanali:** admin botni o'z kanaliga **administrator** (xabar yozish huquqi bilan) qilib qo'shsa, kanal avtomatik ulanadi. Shundan keyin botga kirgan har bir yangi user kanalga ism, @username, ID, til va sana bilan yoziladi. Eski userlar ro'yxati: `/admin` → **📋 Ro'yxatni kanalga yuborish**.
- **Qarzlar ro'yxati:** **📊 Balans va Hisobot** ichida kimga qancha qarz berganingiz (qaytgani ayirib) va kimdan qancha olganingiz odam bo'yicha ko'rinadi. "Qarzimni qaytardim" alohida kategoriya.
- **Kunlik hisobot 21:00 da:** o'sha kuni kirim/chiqim yozgan har bir foydalanuvchiga kunning ro'yxati va jami avtomatik yuboriladi.
- **Har kuni takrorlanadigan reja:** `har kuni soat 9 da kitob o'qishim kerak` — har kuni aynan 9:00 da eslatadi. Bir martalik reja (`ertaga soat 10 da ...`) 30 daqiqa oldin eslatiladi.
- **Yangi o'zbek lotin alifbosi** (ÖRQ-1184): «Özbekça (Lotin)» tanlanganda bot Ş, Ç, Ğ, Ö, ʼ harflari bilan javob beradi; foydalanuvchi eski yoki yangi harflarda yozsa ham tushunadi.
- **Ro'yxatdan o'tish:** `/start` → kanalga obuna → til → **ism familiya** → **telefon raqam** (tugma bilan yoki yozib). Ma'lumotlar Telegram ID bilan userlar kanaliga (kanal ulanmagan bo'lsa adminga) yuboriladi. Admin `/admin` → **📥 Foydalanuvchilar (Excel)** yoki `/users` orqali hammasini `.xlsx` qilib yuklab oladi. O'chirish: `.env` da `REQUIRE_REGISTRATION=0`.
- **Operator bilan aloqa:** user **ℹ️ Yordam** → **👨‍💼 Operator bilan bog'lanish** ni bossa adminga xabar keladi. User yozganlari adminga boradi; admin **✍️ Javob yozish** tugmasi yoki oddiy Telegram «Reply» bilan javob beradi.

## Ishga tushirish tartibi (kompyuterda)

1. Telegramda [@BotFather](https://t.me/BotFather) ga kiring, `/newbot` buyrug'i bilan yangi bot yarating va **Bot Token** ni oling.
2. Loyiha papkasida `.env.example` faylidan `.env` nusxa yarating va `BOT_TOKEN=` qatoriga tokeningizni yozing.
3. `run_bot.bat` faylini ikki marta bosing (yoki terminalda `.\.venv\Scripts\python.exe main.py` buyrug'ini bajaring).

## Doimiy bepul serverga joylash (tavsiya: Oracle Cloud Always Free)

Bot o'chmaydi, ma'lumotlar (SQLite) saqlanib qoladi.

1. [cloud.oracle.com](https://www.oracle.com/cloud/free/) da ro'yxatdan o'ting (karta faqat tekshirish uchun, pul yechilmaydi).
2. **Compute → Instances → Create**: rasm *Ubuntu 22.04/24.04*, shakl *VM.Standard.A1.Flex* (yoki *E2.1.Micro*), SSH kalitni yuklab oling.
3. Kompyuterdan bot papkasini serverga yuklang (`.venv`, `data` shart emas):
   `scp -i kalit.key -r C:\Users\user\Desktop\bot ubuntu@SERVER_IP:~/bot`
4. Serverga kiring va o'rnating:
   `ssh -i kalit.key ubuntu@SERVER_IP` → `bash ~/bot/deploy/setup_vps.sh`
5. Kompyuterdagi lokal botni to'xtating (bitta token ikki joyda ishlamaydi).

Loglar: `sudo journalctl -u moliya-bot -f`. Har kuni 03:00 da baza `~/bot/backups/` ga zaxiralanadi.
Lokal ma'lumotlarni ham ko'chirish uchun 3-qadamda `data\bot.db` ni ham yuklang.

**PostgreSQL ixtiyoriy:** `.env` ga `DATABASE_URL=postgresql://...` (masalan Neon yoki Supabase) yozilsa, bot SQLite o'rniga shu bazadan foydalanadi (`DB_SCHEMA`, standart `moliya`). Lokal ma'lumotlarni ko'chirish: `python migrate_to_postgres.py`.

## Boshqa bepul serverlar (Render.com / Koyeb) — uxlab qoladi, disk o'chadi

Loyiha `Dockerfile`, `Procfile` va `render.yaml` fayllari bilan tayyorlangan (`PORT` yoki `WEBHOOK_URL`/`RENDER_EXTERNAL_URL` avtomatik aniqlanadi):

1. Loyihani GitHub'ga yuklang (`.env` fayli `.gitignore` da, uni yuklamang).
2. [Render.com](https://render.com) (karta talab qilmaydi) yoki [Koyeb](https://www.koyeb.com) / [Railway](https://railway.app) da GitHub repozitoriyani ulang.
3. Environment Variables bo'limiga `BOT_TOKEN` va `TIMEZONE=Asia/Tashkent` ni qo'shing.
4. **Muhim:** Serverga qo'yganda kompyuteringizda ishlab turgan lokal botni to'xtating, aks holda bitta token bilan ikkita joydan ulanish xato beradi. Render Free rejasida disk vaqtinchalik bo'lgani uchun muhim hisobotlarni botdagi **Excel yuklab olish** tugmasi orqali saqlab olish tavsiya etiladi.
