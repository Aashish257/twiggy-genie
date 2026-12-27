"""Recognizes the language of a text by its script and its most common words.

Models sometimes answer a short message in another language. This finds the clear cases. If a
text is not clear, nothing is claimed about it.
"""

import re

ENGLISH = "English"

# Letters that only one language of our users needs, or one group that shares a script.
_SCRIPTS = {
    "Hindi or Marathi": "\u0900-\u097f",
    "Bengali": "\u0980-\u09ff",
    "Punjabi": "\u0a00-\u0a7f",
    "Gujarati": "\u0a80-\u0aff",
    "Tamil": "\u0b80-\u0bff",
    "Telugu": "\u0c00-\u0c7f",
    "Kannada": "\u0c80-\u0cff",
    "Malayalam": "\u0d00-\u0d7f",
    "Urdu or Arabic": "\u0600-\u06ff",
}
HINGLISH = "Hindi in Latin letters"
_HINDI = {HINGLISH, "Hindi or Marathi"}  # The same language, so either is fine.

# Words that are common in one of these languages and rare in the others.
_COMMON = {
    ENGLISH: "a the and or is are of for with without to you your i my me we it this that what"
    " which how can could would like want please order find show get make add something some any"
    " under below from have has not no food free allergic there here do",
    HINGLISH: "mujhe mujhko chahiye chaiye hai hain kya mein nahi nahin karo kar do dijiye"
    " batao bhai ka ki ke ko se aur ek kuch koi wala wali accha khana khane mera meri aap",
    "German": "ich nicht kein keine keinen leider und der die das den dem ein eine einen mit für"
    " sie wir ist sind gibt möchten möchte bitte konnte finden unter über oder auch zum aber",
    "French": "je ne pas le la les des une est avec pour vous nous désolé voudrais voulez sont"
    " dans du mais ou plat aucun aucune pouvez trouvé votre",
    "Spanish": "el la los las una por para con no hay lo siento usted quiero puedo es está que"
    " pero sin encontrado ningún le gustaría su más plato",
    "Italian": "il lo gli una non che per con sono mi dispiace vorrei è della nessun trovato"
    " puoi piatto anche senza ma",
    "Portuguese": "o os as uma não com para você eu desculpe quero posso é está que mas sem"
    " encontrei nenhum gostaria seu mais prato",
    "Dutch": "ik niet geen het een en van voor met u je is zijn wilt helaas graag kan maar ook"
    " gevonden iets",
}
_WORDS = {language: frozenset(words.split()) for language, words in _COMMON.items()}
_NAMES = (
    "english|hindi|hinglish|marathi|bengali|bangla|punjabi|gujarati|tamil|telugu|kannada"
    "|malayalam|urdu|arabic|german|deutsch|french|français|spanish|español|italian|italiano"
    "|portuguese|português|dutch|nederlands"
)
# "Answer in Hindi", but not "Italian food".
_ASKS_FOR_LANGUAGE = re.compile(
    rf"\b(?:in|into|speak|use|auf|en|em)\s+(?:{_NAMES})\b(?!\s+(?:food|style|cuisine|dish))"
    rf"|\b(?:{_NAMES})\s+(?:me|mein|please|bitte)\b",
    re.IGNORECASE,
)
_ENOUGH_TO_OBJECT = 3


def asks_for_language(text: str) -> bool:
    return bool(_ASKS_FOR_LANGUAGE.search(text))


def detect_language(text: str) -> str | None:
    """Return the language of a message, or None if it is not clear."""
    if script := _script(text):
        return script
    hits = _count(text)
    [first, second] = sorted(hits.values(), reverse=True)[:2]
    return max(hits, key=hits.__getitem__) if first > second else None


def is_other_language(reply: str, language: str) -> bool:
    """Whether the reply is clearly not in this language. In doubt, it is not."""
    wanted = _HINDI if language in _HINDI else {language}
    if script := _script(reply):
        return script not in wanted
    hits = _count(reply)
    right = max(hits.get(name, 0) for name in wanted)
    most = max(hits.values())
    return most >= _ENOUGH_TO_OBJECT and most > 2 * right


def _script(text: str) -> str | None:
    letters = sum(character.isalpha() for character in text)
    for language, characters in _SCRIPTS.items():
        # Vowel signs are not letters, so this counts at least as many as there are.
        if len(re.findall(f"[{characters}]", text)) > 0.3 * max(letters, 1):
            return language
    return None


def _count(text: str) -> dict[str, int]:
    words = re.findall(r"[^\W\d_]+", text.lower())
    return {
        language: sum(word in common for word in words) for language, common in _WORDS.items()
    }
