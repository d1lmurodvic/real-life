"""Bot matnlari: o'zbekcha (uz) va ruscha (ru). Admin panel matnlari bot.py ichida (faqat o'zbekcha)."""
from __future__ import annotations

from typing import Set

T = {
    "uz": {
        "choose_lang": "Tilni tanlang / Выберите язык:",
        "welcome": (
            "Assalomu alaykum!\n\n"
            "\"Real life zam-zam\" rasmiy botiga xush kelibsiz.\n\n"
            "Bu yerda siz:\n"
            "• Zam-zam qo'shilgan suvga buyurtma berishingiz\n"
            "• Buyurtmangiz holatini kuzatishingiz\n"
            "• Narxlar va yetkazib berish shartlari bilan tanishishingiz mumkin\n\n"
            "Boshlash uchun quyidagi menyudan kerakli bo'limni tanlang."
        ),
        "btn_order": "🛒 Buyurtma berish",
        "btn_repeat": "🔁 Takrorlash",
        "repeat_intro": "🔁 Oxirgi buyurtmangiz asosida tayyorladim. Narxlar hozirgi narxda. Tekshirib tasdiqlang 👇",
        "repeat_none": "Takrorlash uchun oldingi buyurtma topilmadi. «🛒 Buyurtma berish» ni bosing.",
        "btn_repeat_order": "🔁 Yana buyurtma berish",
        "btn_edit_cart": "✏️ Savatchani o'zgartirish",
        "subtotal": "Mahsulotlar",
        "bonus_line": "🎁 Bonus: {n} ta {product} bepul (−{sum})",
        "bonus_progress": "🎁 Har {every}-chi {product} bepul! Keyingi bepulgacha yana {left} ta.",
        "bonus_progress_once": "🎁 Yangi mijoz bonusi: {every}-chi {product} bepul! Bepulgacha yana {left} ta.",
        "btn_pay_cash": "💵 Naqd pul bilan tasdiqlash",
        "btn_pay_card": "💳 Click / Payme orqali to'lash",
        "pay_title": "Buyurtma #{id}",
        "pay_desc": "Real life zam-zam: {items}",
        "pay_hint": "💳 To'lash uchun yuqoridagi «Pay» tugmasini bosing. Agar to'lamasangiz, operator naqd to'lov bo'yicha bog'lanadi.",
        "pay_unavailable": "⚠️ Onlayn to'lov vaqtincha ishlamayapti. Buyurtmangiz naqd to'lov sifatida qabul qilindi.",
        "paid_ok": "✅ #{id} buyurtma uchun to'lov qabul qilindi. Rahmat!",
        "pay_fail": "To'lovni amalga oshirib bo'lmadi: buyurtma topilmadi, bekor qilingan yoki allaqachon to'langan.",
        "btn_pay_order": "💳 #{id} ni to'lash",
        "user_cancel_paid": "Buyurtma #{id} to'langan. Bekor qilish va pulni qaytarish uchun operatorga qo'ng'iroq qiling.",
        "pay_cash": "💵 Naqd",
        "pay_card": "💳 Karta",
        "paid_yes": "to'langan ✅",
        "paid_no": "to'lanmagan",
        "reminder": "💧 Suvingiz tugamadimi?\n\nOxirgi buyurtmangiz: {items}\nBir bosishda yana buyurtma bering 👇",
        "btn_remind_off": "🔕 Eslatmasin",
        "btn_remind_on": "🔔 Eslatmalarni yoqish",
        "remind_off_ok": "🔕 Eslatmalar o'chirildi. Qayta yoqish: 📦 Buyurtmalarim.",
        "remind_on_ok": "🔔 Eslatmalar yoqildi.",
        "bottles_balance": "♻️ Sizda bizning {n} ta bo'sh idishimiz bor. Keyingi safar kuryerga qaytarishingiz mumkin.",
        "btn_products": "💧 Mahsulotlar va narxlar",
        "btn_delivery": "🚚 Yetkazib berish",
        "btn_my_orders": "📦 Buyurtmalarim",
        "btn_contacts": "📞 Aloqa",
        "btn_lang": "🌐 Til",
        "btn_back": "⬅️ Orqaga",
        "btn_cancel": "❌ Bekor qilish",
        "menu": "Asosiy menyu 👇",
        "products_title": "💧 <b>Mahsulotlar va narxlar</b>\n",
        "price_unknown": "narxi so'raladi",
        "sum": "so'm",
        "choose_product": "Qaysi mahsulotni buyurtma qilasiz? 👇",
        "ask_qty": "<b>{product}</b>\nNechta kerak? Tugmani bosing yoki sonini o'zingiz yozing ({min}–{max}):",
        "ask_edit_qty": "✏️ <b>{product}</b>\nYangi sonini yozing ({min}–{max}).\nHozir savatchada: {qty} ta",
        "bad_qty": "❗️ Faqat butun son yozing, masalan: {min}",
        "min_qty": "📦 Kamida {n} ta buyurtma qilinadi.",
        "max_qty": "❗️ Bitta buyurtmada ko'pi bilan {n} ta. Ko'proq kerak bo'lsa, operatorga qo'ng'iroq qiling.",
        "max_qty_cart": "❗️ Savatchada allaqachon {have} ta bor. Jami {n} tadan oshmasligi kerak.",
        "min_qty_alert": "Kamida {n} ta bo'lishi kerak. Kerak bo'lmasa 🗑 bilan o'chiring.",
        "max_qty_alert": "Ko'pi bilan {n} ta.",
        "add_more": "🛒 <b>Savatcha</b>\n{cart}",
        "cart_hint": "➖ / ➕ bilan sonini o'zgartiring, ✏️ ni bosib sonini qo'lda yozing, 🗑 bilan o'chiring.",
        "cart_empty": "Savatcha bo'sh.",
        "btn_add_more": "➕ Yana mahsulot qo'shish",
        "btn_checkout": "✅ Rasmiylashtirish",
        "btn_to_cart": "🛒 Savatchaga qaytish",
        "ask_name": "👤 Ismingizni yozing:",
        "bad_name": "❗️ Ismni to'g'ri yozing (2–60 ta harf).",
        "ask_phone": "📱 Telefon raqamingizni yuboring: pastdagi tugmani bosing yoki yozing (masalan +998901234567):",
        "btn_send_phone": "📱 Raqamni yuborish",
        "bad_phone": "❗️ Raqam noto'g'ri. Masalan: +998901234567 yoki 901234567",
        "ask_address": "📍 Manzilni yuboring: lokatsiya tugmasini bosing yoki manzilni yozing (tuman, ko'cha, uy):",
        "bad_address": "❗️ Manzilni to'liqroq yozing yoki 📍 lokatsiya yuboring.",
        "btn_send_location": "📍 Lokatsiyani yuborish",
        "btn_prev_location": "📍 Oldingi lokatsiya",
        "order_step_header": "🛒 Buyurtma berish",
        "confirm_step_header": "📝 Buyurtmani tekshirish",
        "already_handled": "Bu amal allaqachon bajarilgan.",
        "ask_comment": "💬 Izoh bormi? (qavat, mo'ljal, qulay vaqt). Bo'lmasa «O'tkazib yuborish» ni bosing.",
        "btn_skip": "➡️ O'tkazib yuborish",
        "confirm": (
            "📝 <b>Buyurtmangizni tekshiring</b>\n\n{cart}\n\n"
            "👤 {name}\n📱 {phone}\n📍 {address}\n💬 {comment}\n\n"
            "Hammasi to'g'rimi?"
        ),
        "btn_confirm": "✅ Tasdiqlash",
        "total": "Jami",
        "location_sent": "lokatsiya yuborildi",
        "no_comment": "yo'q",
        "order_done": (
            "✅ Buyurtmangiz qabul qilindi! Raqami: <b>#{id}</b>\n"
            "Tez orada operatorimiz siz bilan bog'lanadi. Rahmat! 💧"
        ),
        "after_hours": "🌙 Hozir ish vaqtidan tashqari. Operatorimiz soat 10:00 dan keyin siz bilan bog'lanadi.",
        "cancelled": "Buyurtma bekor qilindi.",
        "cart_changed": "❗️ Mahsulotlar ro'yxati yangilangan. Savatchani tekshiring.",
        "no_orders": "Sizda hali buyurtmalar yo'q.",
        "my_orders_title": "📦 <b>Oxirgi buyurtmalaringiz</b>\n",
        "btn_user_cancel": "❌ #{id} ni bekor qilish",
        "user_cancel_ok": "Buyurtma #{id} bekor qilindi.",
        "user_cancel_already": "Buyurtma #{id} allaqachon bekor qilingan.",
        "user_cancel_late": "Buyurtma #{id} allaqachon ishlanmoqda. Bekor qilish uchun operatorga qo'ng'iroq qiling.",
        "contacts": "📞 <b>Aloqa</b>\n\n{phones}\n\nInstagram: {instagram}\n⏰ Ish vaqti: 10:00–22:00",
        "stale": "Bu tugma eskirgan. Menyudan qaytadan tanlang.",
        "use_buttons": "Iltimos, yuqoridagi tugmalardan birini tanlang 👆",
        "status_new": "🆕 Yangi",
        "status_accepted": "👍 Qabul qilindi",
        "status_delivering": "🚚 Yo'lda",
        "status_done": "✅ Yetkazildi",
        "status_cancelled": "❌ Bekor qilindi",
        "status_changed": "Buyurtma #{id} holati: {status}",
    },
    "ru": {
        "choose_lang": "Tilni tanlang / Выберите язык:",
        "welcome": (
            "Здравствуйте!\n\n"
            "Добро пожаловать в официальный бот \"Real life zam-zam\".\n\n"
            "Здесь вы можете:\n"
            "• Заказать воду с добавлением Зам-зам\n"
            "• Отслеживать статус вашего заказа\n"
            "• Ознакомиться с ценами и условиями доставки\n\n"
            "Чтобы начать, выберите нужный раздел в меню ниже."
        ),
        "btn_order": "🛒 Заказать",
        "btn_repeat": "🔁 Повторить",
        "repeat_intro": "🔁 Собрал заказ по вашему последнему. Цены актуальные. Проверьте и подтвердите 👇",
        "repeat_none": "Нет предыдущего заказа для повтора. Нажмите «🛒 Заказать».",
        "btn_repeat_order": "🔁 Заказать снова",
        "btn_edit_cart": "✏️ Изменить корзину",
        "subtotal": "Товары",
        "bonus_line": "🎁 Бонус: {n} шт. {product} бесплатно (−{sum})",
        "bonus_progress": "🎁 Каждая {every}-я {product} бесплатно! До следующей бесплатной: {left} шт.",
        "bonus_progress_once": "🎁 Бонус новому клиенту: {every}-я {product} бесплатно! До бесплатной осталось: {left} шт.",
        "btn_pay_cash": "💵 Подтвердить, оплата наличными",
        "btn_pay_card": "💳 Оплатить через Click / Payme",
        "pay_title": "Заказ #{id}",
        "pay_desc": "Real life zam-zam: {items}",
        "pay_hint": "💳 Для оплаты нажмите кнопку «Pay» выше. Если не оплатите, оператор свяжется насчёт оплаты наличными.",
        "pay_unavailable": "⚠️ Онлайн-оплата временно недоступна. Ваш заказ оформлен с оплатой наличными.",
        "paid_ok": "✅ Оплата заказа #{id} получена. Спасибо!",
        "pay_fail": "Оплата невозможна: заказ не найден, отменён или уже оплачен.",
        "btn_pay_order": "💳 Оплатить #{id}",
        "user_cancel_paid": "Заказ #{id} оплачен. Для отмены и возврата денег позвоните оператору.",
        "pay_cash": "💵 Наличные",
        "pay_card": "💳 Карта",
        "paid_yes": "оплачен ✅",
        "paid_no": "не оплачен",
        "reminder": "💧 Вода не закончилась?\n\nВаш последний заказ: {items}\nЗакажите снова в одно нажатие 👇",
        "btn_remind_off": "🔕 Не напоминать",
        "btn_remind_on": "🔔 Включить напоминания",
        "remind_off_ok": "🔕 Напоминания выключены. Включить: 📦 Мои заказы.",
        "remind_on_ok": "🔔 Напоминания включены.",
        "bottles_balance": "♻️ У вас {n} наших пустых бутылей. В следующий раз можете вернуть курьеру.",
        "btn_products": "💧 Товары и цены",
        "btn_delivery": "🚚 Доставка",
        "btn_my_orders": "📦 Мои заказы",
        "btn_contacts": "📞 Контакты",
        "btn_lang": "🌐 Язык",
        "btn_back": "⬅️ Назад",
        "btn_cancel": "❌ Отмена",
        "menu": "Главное меню 👇",
        "products_title": "💧 <b>Товары и цены</b>\n",
        "price_unknown": "цена по запросу",
        "sum": "сум",
        "choose_product": "Что хотите заказать? 👇",
        "ask_qty": "<b>{product}</b>\nСколько штук? Нажмите кнопку или напишите число ({min}–{max}):",
        "ask_edit_qty": "✏️ <b>{product}</b>\nНапишите новое количество ({min}–{max}).\nСейчас в корзине: {qty} шт.",
        "bad_qty": "❗️ Напишите целое число, например: {min}",
        "min_qty": "📦 Минимальный заказ: {n} шт.",
        "max_qty": "❗️ В одном заказе не более {n} шт. Если нужно больше, позвоните оператору.",
        "max_qty_cart": "❗️ В корзине уже {have} шт. Всего не более {n} шт.",
        "min_qty_alert": "Минимум {n} шт. Если не нужно, удалите кнопкой 🗑.",
        "max_qty_alert": "Не более {n} шт.",
        "add_more": "🛒 <b>Корзина</b>\n{cart}",
        "cart_hint": "Меняйте количество кнопками ➖ / ➕, нажмите ✏️ чтобы ввести число, 🗑 чтобы удалить.",
        "cart_empty": "Корзина пуста.",
        "btn_add_more": "➕ Добавить ещё товар",
        "btn_checkout": "✅ Оформить",
        "btn_to_cart": "🛒 Вернуться в корзину",
        "ask_name": "👤 Напишите ваше имя:",
        "bad_name": "❗️ Напишите имя правильно (2–60 букв).",
        "ask_phone": "📱 Отправьте номер телефона: кнопкой ниже или текстом (например +998901234567):",
        "btn_send_phone": "📱 Отправить номер",
        "bad_phone": "❗️ Неверный номер. Например: +998901234567 или 901234567",
        "ask_address": "📍 Отправьте адрес: нажмите «Локация» или напишите адрес (район, улица, дом):",
        "bad_address": "❗️ Напишите адрес подробнее или отправьте 📍 локацию.",
        "btn_send_location": "📍 Отправить локацию",
        "btn_prev_location": "📍 Прошлая локация",
        "order_step_header": "🛒 Оформление заказа",
        "confirm_step_header": "📝 Проверка заказа",
        "already_handled": "Это действие уже выполнено.",
        "ask_comment": "💬 Есть комментарий? (этаж, ориентир, удобное время). Если нет, нажмите «Пропустить».",
        "btn_skip": "➡️ Пропустить",
        "confirm": (
            "📝 <b>Проверьте заказ</b>\n\n{cart}\n\n"
            "👤 {name}\n📱 {phone}\n📍 {address}\n💬 {comment}\n\n"
            "Всё верно?"
        ),
        "btn_confirm": "✅ Подтвердить",
        "total": "Итого",
        "location_sent": "локация отправлена",
        "no_comment": "нет",
        "order_done": (
            "✅ Заказ принят! Номер: <b>#{id}</b>\n"
            "Скоро наш оператор свяжется с вами. Спасибо! 💧"
        ),
        "after_hours": "🌙 Сейчас нерабочее время. Оператор свяжется с вами после 10:00.",
        "cancelled": "Заказ отменён.",
        "cart_changed": "❗️ Список товаров обновился. Проверьте корзину.",
        "no_orders": "У вас пока нет заказов.",
        "my_orders_title": "📦 <b>Ваши последние заказы</b>\n",
        "btn_user_cancel": "❌ Отменить #{id}",
        "user_cancel_ok": "Заказ #{id} отменён.",
        "user_cancel_already": "Заказ #{id} уже отменён.",
        "user_cancel_late": "Заказ #{id} уже в работе. Для отмены позвоните оператору.",
        "contacts": "📞 <b>Контакты</b>\n\n{phones}\n\nInstagram: {instagram}\n⏰ Время работы: 10:00–22:00",
        "stale": "Эта кнопка устарела. Выберите заново в меню.",
        "use_buttons": "Пожалуйста, выберите одну из кнопок выше 👆",
        "status_new": "🆕 Новый",
        "status_accepted": "👍 Принят",
        "status_delivering": "🚚 В пути",
        "status_done": "✅ Доставлен",
        "status_cancelled": "❌ Отменён",
        "status_changed": "Статус заказа #{id}: {status}",
    },
}


def t(lang: str, key: str, **kw) -> str:
    s = T.get(lang, T["uz"]).get(key) or T["uz"][key]
    return s.format(**kw) if kw else s


def all_variants(key: str) -> Set[str]:
    """Tugma matnining barcha tillardagi variantlari (menyu tugmalarini tanish uchun)."""
    return {T[lang][key] for lang in T}
