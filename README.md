# Real life zam-zam: Telegram bot

Mijozlardan buyurtma qabul qiluvchi bot (o'zbekcha va ruscha) va admin panel.

## Mijoz uchun
- Til tanlash (🇺🇿 / 🇷🇺)
- 🛒 Buyurtma: mahsulot, soni (tugma yoki qo'lda yozish), savatcha (➖ ➕ ✏️ 🗑), ism, telefon, manzil yoki 📍 lokatsiya, izoh, tasdiqlash
- Har bir bosqichda ⬅️ Orqaga va ❌ Bekor qilish
- Keyingi buyurtmada oldingi ism, telefon va manzil tugma bo'lib chiqadi
- 📦 Buyurtmalarim: holatini ko'rish, hali qabul qilinmagan buyurtmani bekor qilish

## Qo'shimcha imkoniyatlar
- 🔁 **Takrorlash**: oxirgi buyurtma bir bosishda qayta tuziladi (hozirgi narx va minimal sonlar bilan qayta tekshiriladi)
- 🔔 **Eslatma**: yetkazilganidan `reminder_days` (7) kun o'tgach, kunduzi bir marta "Suvingiz tugamadimi?" xabari. Mijoz 🔕 bilan o'chira oladi.
  Yangi buyurtma bergan mijozga eslatma bormaydi.
- 📍 **Lokatsiya**: mijoz xaritadan joy yuboradi, admin kartochkasida "Xaritada ochish" havolasi va xarita belgisi
- ♻️ **Bo'sh idish hisobi** (`returnable: true` mahsulotlar): "Yetkazildi" bosilgach admin nechta idish qaytganini tanlaydi,
  mijozdagi idishlar balansi yuritiladi. Xato bo'lsa "♻️ Idishni tuzatish"
- 💳 **Click / Payme**: `.env` ga `PAYMENT_PROVIDER_TOKEN` yozilsa yoqiladi (@BotFather → botingiz → Payments).
  Naqd to'lov doim qoladi. To'langan buyurtmani mijoz o'zi bekor qila olmaydi
- 🎁 **Bonus**: yangi mijozlarga 10-chi 18,9 L bepul — faqat 1 marta (`products.json` → `bonus`, `"once": true`, o'chirish: `"enabled": false`)

## Admin uchun (`.env` dagi ADMIN_IDS)
`/start` yoki `/admin` bosilganda admin panel ochiladi:
- 🆕 Yangi buyurtmalar, 🚚 Faol buyurtmalar: kartochka va holat tugmalari bilan
- 🔎 Buyurtmani topish: raqami bo'yicha
- 📊 Statistika: bugun, shu oy, holatlar bo'yicha
- 📢 Xabar yuborish: hamma foydalanuvchilarga (avval ko'rib, keyin tasdiqlaysiz)
- 👤 Mijoz rejimi: botni mijoz ko'zi bilan sinab ko'rish

Yangi buyurtma admin guruhiga (ADMIN_CHAT_ID) keladi. Holatni o'zgartirganda mijozga avtomatik xabar boradi.
Bekor qilish tasdiq so'raydi. Ikki admin bir vaqtda bossa ham faqat bittasi o'tadi.

## Ishga tushirish
1. Telegramda **@BotFather** ga `/newbot` yozing va **token** oling.
2. `.env.example` ni `.env` deb nusxalang va to'ldiring:
   - `BOT_TOKEN`: token (hech kimga bermang)
   - `ADMIN_CHAT_ID`: buyurtmalar keladigan guruh ID si (guruhga botni qo'shib, `/id` yozing)
   - `ADMIN_IDS`: adminlar ID si, vergul bilan (botga `/id` yozib bilasiz)
3. Narx, minimal va maksimal soni, yetkazib berish va telefonlar `products.json` da. O'zgarsa shu faylni tahrirlang va botni qayta ishga tushiring.
4. O'rnatish va ishga tushirish (Python 3.9+):
   ```
   python3 -m pip install -r requirements.txt
   python3 bot.py
   ```

## Fayllar
- `zamzam.db`: baza (buyurtmalar, foydalanuvchilar). **O'chirmang**, zaxira nusxasini olib turing
- `bot.log`: xatolar va ish jurnali
- `.env`: maxfiy sozlamalar

## fps.ms ga o'rnatish (Pterodactyl panel)
1. panel.fps.ms/deploy → **Containers** → **Python**. Tarif: kamida **256 MB RAM** (c.nano). 128 MB li bepul tarifga aiogram sig'maydi.
2. **Startup** tabida Python versiyasini 3.12 yoki 3.13 qiling. Kirish fayli: `app.py` (zip ichida bor).
3. **Files** tabida bot papkasidagi hamma fayllarni yuklang: `app.py`, `bot.py`, `db.py`, `texts.py`, `products.json`,
   `requirements.txt`, `.env` va eski `zamzam.db` (buyurtmalar saqlanib qolishi uchun).
4. **Console** → **Start**. "Bot ishga tushdi" yozuvi chiqsa, tayyor.
5. Laptopdagi botni o'chiring: bitta token bilan faqat bitta joyda ishlaydi.

Bot har kuni 03:00 da bazani birinchi adminga Telegram'da yuboradi. Istalgan vaqtda: admin panel → 🗄 Baza nusxasi.

## Serverga o'rnatish (Oracle Cloud yoki istalgan Ubuntu 22.04 / 24.04 server)
Skript x86 (AMD) va ARM (Ampere) serverlarda ishlaydi.

1. Laptopdagi botni to'xtating (Ctrl+C). Bitta token bilan faqat bitta joyda bot ishlashi mumkin.
2. Oracle bergan SSH kalitni (`ssh-key-....key`) himoyalang va bot papkasini serverga yuboring:
   ```
   chmod 600 ~/Downloads/ssh-key-*.key
   scp -i ~/Downloads/ssh-key-*.key -r ~/Downloads/zamzam-bot ubuntu@SERVER_IP:~/
   ```
3. Serverga kiring va o'rnating:
   ```
   ssh -i ~/Downloads/ssh-key-*.key ubuntu@SERVER_IP
   cd ~/zamzam-bot && sudo bash deploy/install.sh
   ```
   Skript hammasini o'zi qiladi: Python, kutubxonalar, `.env` va eski bazani ko'chirish,
   kam xotirali serverda swap, server qayta yoqilganda yoki xatoda avtomatik qayta ishga tushirish,
   har kuni 03:00 (Toshkent) da baza zaxira nusxasi: serverda 14 kun va birinchi adminga Telegram'da.

Foydali buyruqlar (serverda):
- `sudo systemctl status zamzam-bot`: bot ishlayaptimi
- `sudo journalctl -u zamzam-bot -f`: jurnalni jonli ko'rish (chiqish: Ctrl+C)
- `sudo systemctl restart zamzam-bot`: qayta ishga tushirish
- `sudo nano /opt/zamzam-bot/.env` yoki `sudo nano /opt/zamzam-bot/products.json`: tahrirlash, keyin restart

**Yangilash:** yangi fayllarni yana `scp` bilan `~/zamzam-bot` ga yuboring va `sudo bash deploy/install.sh` ni qayta ishga tushiring.
Serverdagi `.env` va baza almashtirilmaydi.
