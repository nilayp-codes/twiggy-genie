"""Text the code itself writes to the user: previews, questions, results.

The model never writes these, so the amount, items, delivery time and address the user confirms are
exactly what the server returned (the model can mis-state a number; this code copies it).
Amounts use "Rs", not the rupee sign, so a Windows terminal never chokes on it.
"""

import re
from typing import Any

from app.agent.reading import Lang
from app.money import indian
from app.schemas import CartItemView, OrderView, PreviewResult


def _item_lines(items: list[CartItemView]) -> list[str]:
    return [f"  - {i.qty} x {i.name}: Rs {indian(i.line_total)}" for i in items]


def allergen_line(allergens: list[str]) -> str | None:
    """"Contains: tree nuts". Shown once, in the preview, from the dishes' own tags."""
    return "Contains: " + ", ".join("tree nuts" if a == "tree_nut" else a for a in allergens) if allergens else None


def render_preview(p: PreviewResult, notes: list[str]) -> str:
    """The order summary. `notes` are the code's own limit warnings; the server's warnings follow."""
    lines = [f"Order preview from {p.restaurant_name}:", *_item_lines(p.items)]
    lines.append(f"Total: Rs {indian(p.total)}")
    lines.append(f"Delivery in about {p.eta_min} min to: {p.delivery_address}")
    contains = allergen_line(p.allergens)
    if contains:
        lines.append(contains)
    for note in [*notes, *p.warnings]:
        lines.append(f"Heads up: {note}")
    return "\n".join(lines)


# ---- the code's questions and results, in the language of the user's latest message ------------
# Every "say yes" word here must be one gate.py accepts (a test checks it).

_TEXT: dict[str, dict[Lang, str]] = {
    "preview_question": {
        "en": "Shall I place this order? Reply \"yes\" to confirm, or tell me what to change.",
        "hinglish": "Yeh order place kar doon? Confirm karne ke liye \"haan\" likhiye, ya bataiye kya badalna hai.",
        "hi": "क्या मैं यह ऑर्डर कर दूँ? पक्का करने के लिए \"हाँ\" लिखें, या बताएँ क्या बदलना है।",
    },
    "high_value_extra": {
        "en": " Because the total is above Rs 2,000, I will ask you once more about the amount.",
        "hinglish": " Total Rs 2,000 se upar hai, isliye amount ke liye ek baar aur poochhunga.",
        "hi": " कुल Rs 2,000 से ऊपर है, इसलिए रकम के लिए एक बार और पूछूँगा।",
    },
    "high_value": {
        "en": "This order comes to Rs {total}, which is above Rs 2,000. Do you really want me to place an order of Rs {total}? Reply \"yes\" again to confirm.",
        "hinglish": "Yeh order Rs {total} ka hai, jo Rs 2,000 se upar hai. Kya aap sach mein Rs {total} ka order karna chahte hain? Confirm karne ke liye dobara \"haan\" likhiye.",
        "hi": "यह ऑर्डर Rs {total} का है, जो Rs 2,000 से ऊपर है। क्या आप सच में Rs {total} का ऑर्डर करना चाहते हैं? पक्का करने के लिए दोबारा \"हाँ\" लिखें।",
    },
    # Shown instead of preview_question where the preview is a card with buttons.
    "short_question": {
        "en": "Ready to order?",
        "hinglish": "Order kar doon?",
        "hi": "ऑर्डर कर दूँ?",
    },
    "always_ask": {
        "en": "I always ask for your own yes before placing an order, whoever has approved it.",
        "hinglish": "Order place karne se pehle main hamesha aapki \"haan\" leta hoon, chahe kisi ne bhi approve kiya ho.",
        "hi": "ऑर्डर करने से पहले मैं हमेशा आपकी \"हाँ\" लेता हूँ, चाहे किसी ने भी मंज़ूरी दी हो।",
    },
    "updated": {
        "en": "Here is your updated order.",
        "hinglish": "Yeh raha aapka updated order.",
        "hi": "यह रहा आपका बदला हुआ ऑर्डर।",
    },
    "cart_empty": {
        "en": "Your cart is empty, so there is nothing to order. Tell me what you would like.",
        "hinglish": "Aapka cart khaali hai, isliye order karne ko kuch nahi hai. Bataiye kya chahiye.",
        "hi": "आपका कार्ट खाली है, इसलिए ऑर्डर करने को कुछ नहीं है। बताएँ क्या चाहिए।",
    },
    "surprise": {
        "en": "These are among the best rated for you right now:",
        "hinglish": "Aapke liye abhi ki sabse acchi rating wali dishes mein se:",
        "hi": "आपके लिए अभी सबसे अच्छी रेटिंग वाली डिश में से:",
    },
    "time_left": {
        "en": "About {left} min left. This demo runs deliveries {speed}x faster than real time.",
        "hinglish": "Lagbhag {left} min baaki. Demo mein delivery {speed}x tez chalti hai.",
        "hi": "लगभग {left} मिनट बाकी। डेमो में डिलीवरी {speed} गुना तेज़ चलती है।",
    },
    "demo_speed": {
        "en": "This demo runs deliveries {speed}x faster than real time.",
        "hinglish": "Demo mein delivery {speed}x tez chalti hai.",
        "hi": "डेमो में डिलीवरी {speed} गुना तेज़ चलती है।",
    },
    "none_found": {
        "en": "I found no {what} food in {city}.",
        "hinglish": "{city} mein {what} khaana nahi mila.",
        "hi": "{city} में {what} खाना नहीं मिला।",
    },
    "which_one": {
        "en": "Which one should I order? Reply with its number.",
        "hinglish": "Kaunsa order karoon? Uska number likhiye.",
        "hi": "कौन सा ऑर्डर करूँ? उसका नंबर लिखें।",
    },
    "reask_order": {
        "en": "I need a plain \"yes\" on its own to place the order. Reply \"yes\" to confirm, or tell me what to change.",
        "hinglish": "Order place karne ke liye mujhe sirf \"haan\" chahiye. \"haan\" likhiye, ya bataiye kya badalna hai.",
        "hi": "ऑर्डर करने के लिए मुझे सिर्फ़ \"हाँ\" चाहिए। \"हाँ\" लिखें, या बताएँ क्या बदलना है।",
    },
    "reask_cancel": {
        "en": "I need a plain \"yes\" on its own to cancel order {order_id}. Reply \"yes\" to cancel it, or \"no\" to keep it.",
        "hinglish": "Order {order_id} cancel karne ke liye mujhe sirf \"haan\" chahiye. Cancel karne ke liye \"haan\", rakhne ke liye \"nahi\" likhiye.",
        "hi": "ऑर्डर {order_id} रद्द करने के लिए मुझे सिर्फ़ \"हाँ\" चाहिए। रद्द करने के लिए \"हाँ\", रखने के लिए \"नहीं\" लिखें।",
    },
    "declined_order": {
        "en": "Okay, I have not placed the order. Tell me what you would like to change.",
        "hinglish": "Theek hai, order place nahi kiya. Bataiye kya badalna hai.",
        "hi": "ठीक है, ऑर्डर नहीं किया। बताएँ क्या बदलना है।",
    },
    "declined_cancel": {
        "en": "Okay, order {order_id} stays as it is.",
        "hinglish": "Theek hai, order {order_id} waisa hi rahega.",
        "hi": "ठीक है, ऑर्डर {order_id} वैसा ही रहेगा।",
    },
    "cancelled": {
        "en": "Order {order_id} from {name} is now {status}.",
        "hinglish": "{name} se order {order_id} ab {status} hai.",
        "hi": "{name} का ऑर्डर {order_id} अब {status} है।",
    },
    "cancel_question": {
        "en": "Do you want me to cancel order {order_id} from {name} (Rs {total}, currently {status})? Reply \"yes\" to cancel it, or \"no\" to keep it.",
        "hinglish": "{name} ka order {order_id} (Rs {total}, abhi {status}) cancel kar doon? Cancel karne ke liye \"haan\", rakhne ke liye \"nahi\" likhiye.",
        "hi": "क्या मैं {name} का ऑर्डर {order_id} (Rs {total}, अभी {status}) रद्द कर दूँ? रद्द करने के लिए \"हाँ\", रखने के लिए \"नहीं\" लिखें।",
    },
    "expired": {
        "en": "That preview has expired, so here is a fresh one.",
        "hinglish": "Woh preview expire ho gaya, yeh naya preview hai.",
        "hi": "वह प्रीव्यू समय पूरा होने से रद्द हो गया, यह नया प्रीव्यू है।",
    },
    "stale": {
        "en": "That preview is no longer valid (the cart or the time changed), so here is a fresh one.",
        "hinglish": "Woh preview ab valid nahi hai (cart ya time badal gaya), yeh naya preview hai.",
        "hi": "वह प्रीव्यू अब मान्य नहीं है (कार्ट या समय बदल गया), यह नया प्रीव्यू है।",
    },
    "cart_unchanged": {
        "en": "I have not changed your cart. Tell me the change again, naming the dish.",
        "hinglish": "Maine aapka cart nahi badla hai. Dish ka naam lekar change dobara bataiye.",
        "hi": "मैंने आपका कार्ट नहीं बदला है। डिश का नाम लेकर बदलाव फिर बताएँ।",
    },
    "what_food": {
        "en": "What do you feel like eating: a particular dish, a cuisine, or something spicy, sweet or light?",
        "hinglish": "Aaj kya khaane ka mann hai: koi dish, cuisine, ya kuch teekha, meetha ya halka?",
        "hi": "आज क्या खाने का मन है: कोई डिश, कोई क्यूज़ीन, या कुछ तीखा, मीठा या हल्का?",
    },
    "no_usual": {
        "en": "You have no past orders yet, so there is no usual to repeat.",
        "hinglish": "Aapka abhi tak koi purana order nahi hai, isliye usual abhi kuch nahi hai.",
        "hi": "आपका अभी तक कोई पुराना ऑर्डर नहीं है, इसलिए दोहराने को कुछ नहीं है।",
    },
    "usual_none": {
        "en": "You have no past orders yet, so there is nothing to repeat. What would you like to eat?",
        "hinglish": "Aapka abhi tak koi purana order nahi hai. Kya khaana chahenge?",
        "hi": "आपका अभी तक कोई पुराना ऑर्डर नहीं है। क्या खाना चाहेंगे?",
    },
    "usual_missing": {
        "en": "I could not find that order among your past orders. Tell me what you would like.",
        "hinglish": "Woh order aapke purane orders mein nahi mila. Bataiye kya chahiye.",
        "hi": "वह ऑर्डर आपके पुराने ऑर्डर में नहीं मिला। बताएँ क्या चाहिए।",
    },
    "usual_intro": {
        "en": "Here is your usual from {name}.",
        "hinglish": "Yeh raha {name} se aapka usual.",
        "hi": "यह रहा {name} से आपका हमेशा वाला ऑर्डर।",
    },
    "last_intro": {
        "en": "Here is your last order from {name}.",
        "hinglish": "Yeh raha {name} se aapka pichla order.",
        "hi": "यह रहा {name} से आपका पिछला ऑर्डर।",
    },
    "again_intro": {
        "en": "Here is that order from {name} again.",
        "hinglish": "{name} se wahi order dobara.",
        "hi": "{name} से वही ऑर्डर दोबारा।",
    },
    "usual_which": {
        "en": "You have ordered these equally often. Which one? Reply with its number.",
        "hinglish": "Yeh dono barabar baar order hue hain. Kaunsa chahiye? Uska number likhiye.",
        "hi": "ये बराबर बार ऑर्डर हुए हैं। कौन सा चाहिए? उसका नंबर लिखें।",
    },
    "usual_blocked": {
        "en": "I cannot order {what} from {name} now: {reason}",
        "hinglish": "{name} se {what} abhi order nahi ho sakta: {reason}",
        "hi": "{name} से {what} अभी ऑर्डर नहीं हो सकता: {reason}",
    },
    "usual_offer_one": {
        "en": "You have also ordered this before: {what} from {name}, Rs {total}. Reply \"yes\" for it, or tell me what you would like.",
        "hinglish": "Aapne yeh bhi order kiya tha: {name} se {what}, Rs {total}. Chahiye to \"haan\" likhiye, ya bataiye kya chahiye.",
        "hi": "आपने यह भी ऑर्डर किया था: {name} से {what}, Rs {total}। चाहिए तो \"हाँ\" लिखें, या बताएँ क्या चाहिए।",
    },
    "usual_offer": {
        "en": "These past orders of yours are still possible. Reply with a number.",
        "hinglish": "Aapke yeh purane order abhi ho sakte hain. Number likhiye.",
        "hi": "आपके ये पुराने ऑर्डर अभी हो सकते हैं। नंबर लिखें।",
    },
    "usual_replace": {
        "en": "Your cart already has {have}. Replace it with {what} from {name}? Reply \"yes\" to replace it, or tell me what to change.",
        "hinglish": "Cart mein pehle se {have} hai. Ise hata kar {name} se {what} rakh doon? \"haan\" likhiye, ya bataiye kya badalna hai.",
        "hi": "कार्ट में पहले से {have} है। इसे हटाकर {name} से {what} रख दूँ? \"हाँ\" लिखें, या बताएँ क्या बदलना है।",
    },
    "usual_reask": {
        "en": "Should I replace your cart? Reply \"yes\" to replace it, or \"no\" to keep it.",
        "hinglish": "Cart badal doon? Badalne ke liye \"haan\" likhiye, rakhne ke liye \"nahi\".",
        "hi": "कार्ट बदल दूँ? बदलने के लिए \"हाँ\" लिखें, रखने के लिए \"नहीं\"।",
    },
    "usual_kept": {
        "en": "Okay, your cart stays as it is. Tell me what you would like.",
        "hinglish": "Theek hai, cart waisa hi hai. Bataiye kya chahiye.",
        "hi": "ठीक है, कार्ट वैसा ही है। बताएँ क्या चाहिए।",
    },
    "qty_done": {
        "en": "Your cart now has {qty} x {name} ({id}).",
        "hinglish": "Ab cart mein {qty} x {name} ({id}) hai.",
        "hi": "अब कार्ट में {qty} x {name} ({id}) है।",
    },
    "qty_max": {
        "en": "The most for one dish is {max}, so I have not changed your cart. Tell me a number up to {max}.",
        "hinglish": "Ek dish ki maximum quantity {max} hai, isliye cart nahi badla. {max} tak koi number likhiye.",
        "hi": "एक डिश ज़्यादा से ज़्यादा {max} ली जा सकती है, इसलिए कार्ट नहीं बदला। {max} तक कोई संख्या लिखें।",
    },
    "which_qty": {
        "en": "Which dish should I make {qty}? Reply with its number.",
        "hinglish": "Kis dish ko {qty} karoon? Uska number likhiye.",
        "hi": "किस डिश को {qty} करूँ? उसका नंबर लिखें।",
    },
    "which_replace": {
        "en": "Which dish should {name} replace? Reply with its number.",
        "hinglish": "{name} kis dish ki jagah rakhoon? Uska number likhiye.",
        "hi": "{name} किस डिश की जगह रखूँ? उसका नंबर लिखें।",
    },
    "replace_all": {
        "en": "{name} is from {place}, and a cart holds one restaurant. Replace your whole cart ({have}) with it? Reply \"yes\" to replace it, or \"no\" to keep your cart.",
        "hinglish": "{name} {place} se hai, aur cart mein ek hi restaurant ho sakta hai. Poora cart ({have}) hata kar ise rakh doon? Badalne ke liye \"haan\", rakhne ke liye \"nahi\" likhiye.",
        "hi": "{name} {place} से है, और कार्ट में एक ही रेस्टोरेंट हो सकता है। पूरा कार्ट ({have}) हटाकर इसे रख दूँ? बदलने के लिए \"हाँ\", रखने के लिए \"नहीं\" लिखें।",
    },
    "replaced": {
        "en": "I replaced {old} with {name} ({id}).",
        "hinglish": "{old} ki jagah ab {name} ({id}) hai.",
        "hi": "{old} की जगह अब {name} ({id}) है।",
    },
    "like_these": {
        "en": "Close to {name}:",
        "hinglish": "{name} jaise options:",
        "hi": "{name} जैसे विकल्प:",
    },
    "other_these": {
        "en": "Nothing close to {name} fits, so here is what else you can have:",
        "hinglish": "{name} jaisa kuch nahi mila, par ye le sakte hain:",
        "hi": "{name} जैसा कुछ नहीं मिला, पर ये ले सकते हैं:",
    },
    "pick_to_swap": {
        "en": "Pick one and I will swap it in.",
        "hinglish": "Koi ek chuniye, main badal doonga.",
        "hi": "कोई एक चुनें, मैं बदल दूँगा।",
    },
    "nothing_else": {
        "en": "I found no other dish that fits. Your cart is as it was.",
        "hinglish": "Aur koi fit hone wali dish nahi mili. Cart waisa hi hai.",
        "hi": "और कोई ठीक बैठने वाली डिश नहीं मिली। कार्ट वैसा ही है।",
    },
    "already_in": {
        "en": "{name} ({id}) is already in your cart.",
        "hinglish": "{name} ({id}) pehle se cart mein hai.",
        "hi": "{name} ({id}) पहले से कार्ट में है।",
    },
    "placed": {
        "en": "Order placed. Order id: {order_id}",
        "hinglish": "Order place ho gaya. Order id: {order_id}",
        "hi": "ऑर्डर हो गया। ऑर्डर आईडी: {order_id}",
    },
}


def say(key: str, lang: Lang = "en", **values: object) -> str:
    return _TEXT[key][lang].format(**values)


def time_left(order: dict[str, Any], words: str, lang: Lang) -> str | None:
    """The wait for a tracked order when the simulator runs faster than real time. None in real time or
    when it is over. Minutes the reply already names are not repeated."""
    left, speed = order.get("minutes_left"), float(order.get("sim_speed") or 1)
    if not left or speed <= 1:
        return None
    named = re.search(rf"(?<!\d){left}\s*-?\s*(?:min|मिनट)", words, re.I)
    return say("demo_speed" if named else "time_left", lang, left=left, speed=f"{speed:g}")


def preview_question(p: PreviewResult, lang: Lang = "en") -> str:
    extra = say("high_value_extra", lang) if p.needs_high_value_confirmation else ""
    return say("preview_question", lang) + extra


def high_value_question(total: int, lang: Lang = "en") -> str:
    return say("high_value", lang, total=indian(total))


def reask_order(lang: Lang = "en") -> str:
    return say("reask_order", lang)


def reask_cancel(order_id: str, lang: Lang = "en") -> str:
    return say("reask_cancel", lang, order_id=order_id)


def declined_order(lang: Lang = "en") -> str:
    return say("declined_order", lang)


def declined_cancel(order_id: str, lang: Lang = "en") -> str:
    return say("declined_cancel", lang, order_id=order_id)


def render_order(o: OrderView, lang: Lang = "en") -> str:
    lines = [say("placed", lang, order_id=o.order_id), f"Status: {o.status}", f"From {o.restaurant_name}:"]
    lines += _item_lines(o.items)
    lines.append(f"Total: Rs {indian(o.total)}")
    lines.append(f"Delivery in about {o.eta_min} min to: {o.delivery_address}")
    return "\n".join(lines)


def render_cancelled(o: OrderView, lang: Lang = "en") -> str:
    return say("cancelled", lang, order_id=o.order_id, name=o.restaurant_name, status=o.status)


def cancel_question(o: OrderView, lang: Lang = "en") -> str:
    return say("cancel_question", lang, order_id=o.order_id, name=o.restaurant_name, total=indian(o.total), status=o.status)


def render_error(error: dict[str, Any]) -> str:
    return f"I could not do that: {error.get('message', 'something went wrong')} ({error.get('code', 'ERROR')})."


STEP_LIMIT_TEXT = (
    "That is taking more steps than I allow myself in one go, so I am stopping here. "
    "Tell me what to do next, or ask again in a simpler way."
)
# One friendly line for every outage: busy, spend limit, model down, ordering system unreachable. The
# real reason is logged on the server; a user can do nothing with it.
BUSY_TEXT = "Genie is busy, please try again in a little while. Your cart and this chat are saved."
ALREADY_PLACED_TEXT = "That order was already placed, so I have not placed it again. You will find it in your orders."
UNCONFIRMED_TEXT = (
    "I could not confirm that the order went through. Reply \"yes\" again in a moment: "
    "the same order can never be placed twice."
)


# ---- cleaning the model's own text ------------------------------------------------------------

SENTENCE_END = re.compile(r"(?<=[.!?\u0964\uff1f])\s+")  # also the Hindi danda and the full-width ?
# A question that forgot its question mark ("Would you like ...", "kya aap ..."), English and Hinglish.
_QUESTION_OPENER = re.compile(
    r"^\W*(would you|do you|did you|are you|is that|should i|shall i|can i|could i|want me to|kya\b|\u0915\u094d\u092f\u093e)", re.I
)


def is_question(sentence: str) -> bool:
    return "?" in sentence or "\uff1f" in sentence or bool(_QUESTION_OPENER.match(sentence))


def strip_questions(text: str) -> str:
    """The model's text up to (not including) its first question.

    Used when the code is about to ask its own question (the preview or the cancel question). Two
    questions on screen make a "yes" ambiguous: the model once asked "keep it anyway, or swap for X?"
    and the code then asked "Shall I place this order?". Everything after the first question is
    dropped too, because it usually explains that question ("That one is spice level 3").
    """
    out: list[str] = []
    for line in text.splitlines():
        kept: list[str] = []
        found = False
        for sentence in SENTENCE_END.split(line.strip()):
            if is_question(sentence):
                found = True
                break
            kept.append(sentence)
        if kept and any(k.strip() for k in kept):
            out.append(" ".join(kept))
        elif not found:
            out.append("")  # keep blank lines between paragraphs
        if found:
            break
    return "\n".join(out).strip()
