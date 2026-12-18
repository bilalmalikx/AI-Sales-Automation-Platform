"""Small deterministic language hints; the model follows the latest user, never tool data."""

import re


def response_language(message: str) -> str:
    text = message.casefold()
    if re.search(r"\b(in english|english mein|english main|reply in english)\b", text):
        return "English"
    if re.search(r"\broman urdu\b", text):
        return "Roman Urdu"
    if re.search(r"[\u0600-\u06ff]", text):
        return "Urdu"
    if re.search(r"[\u0900-\u097f]", text):
        return "Hindi"
    if re.search(
        r"\b(mujhay|mujhe|dikhao|batao|kitni|kitny|kitne|karo|kro|hain|hai|han|haan|shukriya|salam|aoa|assalamualaikum|kaise|kaisay|meri|mera|aap|theek|kya|nhi|nahi|nahin|btao|bhi|mere|ko|ki|kay)\b",
        text,
    ):
        return "Roman Urdu"
    return "English"


def conversation_text(intent, language):
    en = {
        "GREETING": "Hello! How can I help you today?",
        "GENERAL_CONVERSATION": "Happy to help. What would you like to do next?",
        "PRODUCT_HELP": "I can help you find leads, understand campaigns and prepare outreach drafts. Changes require a separate preview and your confirmation.",
        "CLARIFICATION_REQUIRED": "What would you like help with? Please describe the lead, campaign or task.",
        "OUT_OF_SCOPE": "I cannot help with that request. You can ask about your sales workspace.",
    }
    roman = {
        "GREETING": "Salam! Main aapki kis tarah madad kar sakta hoon?",
        "GENERAL_CONVERSATION": "Theek hai. Jab zaroorat ho, apna sawal bata dein.",
        "PRODUCT_HELP": "Main leads dhoondhne, campaigns samajhne aur outreach drafts tayyar karne mein madad kar sakta hoon. Changes ke liye alag preview aur aapki confirmation zaroori hai.",
        "CLARIFICATION_REQUIRED": "Aap kis cheez ke bare mein pooch rahe hain? Lead, campaign ya kaam ki detail bata dein.",
        "OUT_OF_SCOPE": "Main is request mein madad nahin kar sakta. Sales workspace ka sawal pooch sakte hain.",
    }
    urdu = {
        "GREETING": "السلام علیکم! میں آپ کی کس طرح مدد کر سکتا ہوں؟",
        "GENERAL_CONVERSATION": "ضرور، بتائیں آپ کو کس کام میں مدد چاہیے؟",
        "PRODUCT_HELP": "میں لیڈز تلاش کرنے، مہمات سمجھنے اور ای میل کے مسودے تیار کرنے میں مدد کر سکتا ہوں\u06d4 تبدیلی سے پہلے آپ کی منظوری ضروری ہے\u06d4",
        "CLARIFICATION_REQUIRED": "آپ کس کام کے بارے میں پوچھ رہے ہیں؟ براہ کرم مزید تفصیل بتائیں\u06d4",
        "OUT_OF_SCOPE": "آپ اپنے سیلز ورک اسپیس کے بارے میں سوال پوچھ سکتے ہیں\u06d4",
    }
    hindi = {
        "GREETING": "नमस्ते! मैं आपकी कैसे मदद कर सकता हूँ?",
        "GENERAL_CONVERSATION": "ज़रूर, बताइए आपको किस काम में मदद चाहिए?",
        "PRODUCT_HELP": "मैं लीड्स खोजने, कैंपेन समझने और ईमेल ड्राफ्ट तैयार करने में मदद कर सकता हूँ। बदलाव से पहले आपकी मंज़ूरी ज़रूरी है।",
        "CLARIFICATION_REQUIRED": "आप किस काम के बारे में पूछ रहे हैं? कृपया थोड़ा विस्तार से बताइए।",
        "OUT_OF_SCOPE": "आप अपने सेल्स वर्कस्पेस के बारे में सवाल पूछ सकते हैं।",
    }
    return {"Roman Urdu": roman, "Urdu": urdu, "Hindi": hindi}.get(language, en).get(intent)
