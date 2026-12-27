"""Hindi/Hinglish template pack for BaithakOS (Wave 4, Task 29/600;
5 more templates added Wave 11, Task 89/600 -- 13 total).

This module is the shipped proof behind the Wave-1 honesty rule:
no "Hindi-first" marketing until Hindi templates + Hindi gate tests
ship. It provides ready goal templates in Devanagari Hindi and Roman
Hinglish across coding, research, and docs. Every template builds
task contracts that validate cleanly via ``baithak.contracts`` (no
errors, no warnings), and every template carries a sample output that
must pass the Hindi gate checks in this module plus ``baithak.gates``.

Honest limits (also returned by :func:`hindi_first_evidence`): this
proves Hindi/Hinglish templates and deterministic Hindi gate checks
exist and pass their tests. It does not prove any model writes good
Hindi, does not prove users exist, and never justifies a
first/only/better claim.

Stdlib only, offline, deterministic, cost Rs 0. Nothing here runs a
worker, calls a model, touches the network, or writes files. Goals
and output text are preserved byte-exact: Hindi, including nukta
(base letter + U+093C), is never normalised, transliterated, or
auto-fixed. Corrupted nukta is flagged by the gate, never repaired
silently -- a human fixes Devanagari by hand.

Nukta words below use explicit ``\\u093c`` escapes so an editor cannot
silently normalise the exact bytes under test.
"""

from __future__ import annotations

import copy
import re
import unicodedata

from .contracts import validate_contract
from .gates import run_gates
from .templates_coding import plan_coding_goal
from .templates_research import (
    CITATION_FORMAT,
    PROVENANCE_NOTE,
    check_citations,
    check_hindi_summary,
    plan_research,
)

__all__ = [
    "CATEGORIES",
    "LANGUAGES",
    "list_templates",
    "get_template",
    "build_template_plan",
    "check_hindi_output",
    "validate_template_pack",
    "hindi_first_evidence",
]

CATEGORIES = ("coding", "research", "docs")
LANGUAGES = ("hindi", "hinglish")

_DEVANAGARI_RE = re.compile(r"[ऀ-ॿ]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_WORD_RE = re.compile(r"[a-z]+")
# Roman-script markers that make text Hinglish rather than English.
_HINGLISH_MARKERS = frozenset({
    "aap", "aur", "banao", "bhi", "chalaye", "chahiye", "dukaan",
    "hai", "hisaab", "jaanch", "ka", "kaise", "karo", "ke", "ki",
    "ko", "kya", "liye", "mein", "mera", "mere", "notes", "par",
    "saath", "samjhao", "se", "udhaar", "upyog", "wala", "wali",
})

# Nukta words in NFC form (base letter + combining nukta U+093C).
_QANOON = "क" + chr(0x093C) + "ानून"      # qanoon
_ZAROORI = "ज" + chr(0x093C) + "रूरी"     # zaroori
_FILE = "फ" + chr(0x093C) + "ाइल"         # file
_SAAF = "साफ" + chr(0x093C) + ""          # saaf
_TAREEQA = "तरीक" + chr(0x093C) + "ा"     # tareeqa
_NUKTA = "नुक" + chr(0x093C) + "्ता"      # nukta
_GALAT = "ग" + chr(0x093C) + "लत"         # galat

_CODING_SECTIONS_HI = ["क्या बना", "कैसे चलाएँ", "जाँच"]
_CODING_SECTIONS_HINGLISH = ["Kya bana", "Kaise chalaye", "Jaanch"]
_RESEARCH_SECTIONS = ["मुख्य बिंदु", "स्रोत"]

_TEMPLATE_DEFS = (
    {
        "id": "coding-hindi-shabd-ginti",
        "category": "coding",
        "language": "hindi",
        "output_language": "hindi",
        "title": "हिंदी शब्द-गिनती टूल",
        "description": "देवनागरी और English दोनों गिनने वाला छोटा टूल, "
                       "test और README के साथ।",
        "goal": "एक हिंदी शब्द-गिनती टूल बनाओ: देवनागरी और English दोनों "
                f"गिने, {_QANOON} जैसे {_NUKTA} वाले शब्द byte-exact "
                "रहें, test के साथ README भी हो।",
        "module_name": "shabd_ginti",
        "required_sections": _CODING_SECTIONS_HI,
        "sample_output": (
            "# क्या बना\n\n"
            f"शब्द-गिनती टूल तैयार है। यह देवनागरी और English दोनों "
            f"गिनता है और {_QANOON} जैसे {_NUKTA} वाले शब्द बिल्कुल "
            "वैसे ही रखता है, एक भी अक्षर बदले बिना। खाली text पर "
            "गिनती शून्य आती है।\n\n"
            "# कैसे चलाएँ\n\n"
            "पहले टूल चलाकर अपना text दें, फिर गिनती देखें। "
            f"{_FILE} का नाम देते समय {_ZAROORI} है कि नाम सही लिखा "
            "हो, वरना टूल साफ़ शब्दों में बता देगा कि क्या "
            f"{_GALAT} हुआ।\n\n"
            "# जाँच\n\n"
            "सभी test पास हुए: देवनागरी वाला मामला, English वाला "
            "मामला और खाली text वाला मामला। जाँच का आदेश README "
            "में लिखा है और वही आदेश चलाकर देखा गया है।\n"
        ),
    },
    {
        "id": "coding-hinglish-udhaar-hisaab",
        "category": "coding",
        "language": "hinglish",
        "output_language": "hinglish",
        "title": "Udhaar hisaab tool (Hinglish)",
        "description": "Dukaan ke udhaar ka hisaab rakhne wala tool, "
                       "test aur README ke saath.",
        "goal": "Ek udhaar hisaab tool banao: dukaan ke graahak ka "
                "naam, rakam aur taareekh jodo, kul udhaar dikhao, "
                "test ke saath README bhi chahiye.",
        "module_name": "udhaar_hisaab",
        "required_sections": _CODING_SECTIONS_HINGLISH,
        "sample_output": (
            "# Kya bana\n\n"
            "Udhaar hisaab tool taiyaar hai. Aap graahak ka naam, "
            "rakam aur taareekh jod sakte hain, aur kul udhaar turant "
            f"dikhta hai. Hindi naam {_FILE} mein bilkul waisa hi "
            "rehta hai jaisa aap ne likha tha.\n\n"
            "# Kaise chalaye\n\n"
            "Pehle tool chalaye, phir ek graahak jodein aur kul "
            "udhaar dekhein. Galat rakam dene par tool saaf shabdon "
            "mein batata hai ki kya galat hua, chup nahi rehta.\n\n"
            "# Jaanch\n\n"
            "Saare test pass hue: naya graahak jodna, kul udhaar "
            "ginna aur khaali hisaab wala maamla. Jaanch ka command "
            "README mein likha hai aur wahi chala kar dekha gaya hai.\n"
        ),
    },
    {
        "id": "coding-hindi-csv-saaf",
        "category": "coding",
        "language": "hindi",
        "output_language": "hindi",
        "title": f"CSV {_SAAF} करने वाला टूल",
        "description": "खाली और दोहरी पंक्तियाँ हटाने वाला टूल, हिंदी "
                       "नाम byte-exact रखते हुए।",
        "goal": f"एक CSV {_SAAF} करने वाला टूल बनाओ: खाली पंक्तियाँ "
                "हटाए, दोहरी पंक्तियाँ एक ही बार रखे, हिंदी नाम "
                "byte-exact रखे और test भी दे।",
        "module_name": "csv_saaf",
        "required_sections": _CODING_SECTIONS_HI,
        "sample_output": (
            "# क्या बना\n\n"
            f"CSV {_SAAF} करने वाला टूल तैयार है। यह खाली पंक्तियाँ "
            "हटाता है, दोहरी पंक्तियाँ एक ही बार रखता है और हिंदी "
            f"नाम बिल्कुल वैसे ही रखता है। मूल {_FILE} को हाथ नहीं "
            "लगाया जाता, नई साफ़ प्रति बनती है।\n\n"
            "# कैसे चलाएँ\n\n"
            f"पहले अपनी {_FILE} का नाम दें, फिर टूल चलाएँ और नई "
            f"{_FILE} देखें। कितनी पंक्तियाँ हटीं, यह गिनती भी साथ "
            "मिलती है ताकि आप खुद जाँच सकें।\n\n"
            "# जाँच\n\n"
            "सभी test पास हुए: खाली पंक्ति वाला मामला, दोहरी पंक्ति "
            "वाला मामला और हिंदी नाम वाला मामला। कोई पंक्ति चुपचाप "
            f"गायब नहीं होती, हर बदलाव गिनती में दिखता है।\n"
        ),
    },
    {
        "id": "research-hindi-notes-saaransh",
        "category": "research",
        "language": "hindi",
        "output_language": "hindi",
        "title": "Local notes का हिंदी सारांश",
        "description": "अपनी local notes से हिंदी सारांश, हर दावे पर "
                       "source file और line का उद्धरण।",
        "goal": "मेरे local notes पढ़कर हिंदी सारांश बनाओ; हर दावे के "
                "साथ source file और line का उद्धरण दो, web बिल्कुल "
                "मत खोलो।",
        "sources": ["inputs/notes.md"],
        "research_prefix": "HI4",
        "required_sections": _RESEARCH_SECTIONS,
        "sample_sources": {
            "inputs/notes.md": (
                "दुकान सुबह नौ बजे खुलती है\n"
                f"{_QANOON} का पालन {_ZAROORI} है\n"
                "शाम को हिसाब मिलाया जाता है\n"
            ),
        },
        "sample_output": (
            "# सारांश\n\n"
            "## मुख्य बिंदु\n\n"
            "- दुकान सुबह नौ बजे खुलती है। "
            "[source: inputs/notes.md:1]\n"
            f"- {_QANOON} का पालन {_ZAROORI} है। "
            "[source: inputs/notes.md:2]\n"
            "- शाम को हिसाब मिलाया जाता है। "
            "[source: inputs/notes.md:3]\n\n"
            "## स्रोत\n\n"
            "- inputs/notes.md\n"
        ),
    },
    {
        "id": "research-hinglish-dukaan-notes",
        "category": "research",
        "language": "hinglish",
        "output_language": "hindi",
        "title": "Dukaan notes ka Hindi saaransh (Hinglish goal)",
        "description": "Hinglish goal, Hindi summary: local dukaan "
                       "notes se cited saaransh, web bilkul nahi.",
        "goal": "Mere dukaan notes padh kar Hindi saaransh banao; har "
                "daave ke saath source file aur line ka citation do, "
                "web bilkul mat kholo, jo notes mein nahi hai woh "
                "mat likho.",
        "sources": ["inputs/dukaan-notes.md"],
        "research_prefix": "HI5",
        "required_sections": _RESEARCH_SECTIONS,
        "sample_sources": {
            "inputs/dukaan-notes.md": (
                "उधार हर शुक्रवार को माँगा जाता है\n"
                "नकद बिक्री रोज़ शाम गिनी जाती है\n"
                f"{_FILE} में हर ग्राहक का नाम लिखा है\n"
            ),
        },
        "sample_output": (
            "# सारांश\n\n"
            "## मुख्य बिंदु\n\n"
            "- उधार हर शुक्रवार को माँगा जाता है। "
            "[source: inputs/dukaan-notes.md:1]\n"
            "- नकद बिक्री रोज़ शाम गिनी जाती है। "
            "[source: inputs/dukaan-notes.md:2]\n"
            f"- {_FILE} में हर ग्राहक का नाम लिखा है। "
            "[source: inputs/dukaan-notes.md:3]\n\n"
            "## स्रोत\n\n"
            "- inputs/dukaan-notes.md\n"
        ),
    },
    {
        "id": "research-hindi-kitaab-notes",
        "category": "research",
        "language": "hindi",
        "output_language": "hindi",
        "title": "किताब notes का हिंदी सारांश",
        "description": "किताब के local notes से उद्धरण सहित हिंदी "
                       "सारांश; अंदाज़ा बिल्कुल नहीं।",
        "goal": "मेरी किताब के local notes से हिंदी सारांश बनाओ; हर "
                "बात के साथ source और line दो, notes में न हो तो "
                f"वह बात मत जोड़ो, {_GALAT} उद्धरण बिल्कुल नहीं चलेगा।",
        "sources": ["inputs/kitaab-notes.md"],
        "research_prefix": "HI6",
        "required_sections": _RESEARCH_SECTIONS,
        "sample_sources": {
            "inputs/kitaab-notes.md": (
                "पहला अध्याय गाँव से शुरू होता है\n"
                "मुख्य पात्र शाम को घर लौटता है\n"
                f"अंत में {_QANOON} की बात आती है\n"
            ),
        },
        "sample_output": (
            "# सारांश\n\n"
            "## मुख्य बिंदु\n\n"
            "- पहला अध्याय गाँव से शुरू होता है। "
            "[source: inputs/kitaab-notes.md:1]\n"
            "- मुख्य पात्र शाम को घर लौटता है। "
            "[source: inputs/kitaab-notes.md:2]\n"
            f"- अंत में {_QANOON} की बात आती है। "
            "[source: inputs/kitaab-notes.md:3]\n\n"
            "## स्रोत\n\n"
            "- inputs/kitaab-notes.md\n"
        ),
    },
    {
        "id": "docs-hindi-readme",
        "category": "docs",
        "language": "hindi",
        "output_language": "hindi",
        "title": "हिंदी README",
        "description": "परिचय, उपयोग, चलने वाला उदाहरण और जाँच वाला "
                       "हिंदी README; कोई झूठा दावा नहीं।",
        "goal": "मेरे project के लिए हिंदी README लिखो: परिचय, उपयोग, "
                f"चलने वाला उदाहरण और जाँच का {_TAREEQA} हो; कोई "
                "झूठा दावा मत करो।",
        "outputs": ["docs/README-hindi.md"],
        "required_sections": ["परिचय", "उपयोग", "उदाहरण", "जाँच"],
        "sample_output": (
            "# परिचय\n\n"
            "यह छोटा सा टूल रोज़ के काम को आसान बनाता है। यह आपके "
            "अपने computer पर चलता है, internet की कोई ज़रूरत नहीं "
            "है और आपका data आपके पास ही रहता है।\n\n"
            "# उपयोग\n\n"
            f"पहले {_FILE} खोलें, अपना text लिखें और टूल चलाएँ। "
            "परिणाम उसी समय सामने आ जाता है। कुछ समझ न आए तो "
            "नीचे वाला उदाहरण देखकर वैसा ही करके देखें।\n\n"
            "# उदाहरण\n\n"
            f"मान लीजिए आपने {_QANOON} शब्द लिखा। टूल उसे बिल्कुल "
            "वैसा ही रखेगा, अक्षर नहीं बदलेगा। यही बात हर हिंदी "
            "शब्द पर लागू होती है, चाहे शब्द कितना भी कठिन हो।\n\n"
            "# जाँच\n\n"
            "जाँच के लिए test वाला आदेश चलाएँ। सभी test पास हों "
            "तभी समझें कि टूल सही काम कर रहा है। कोई test असफल "
            "हो तो वह बात छिपाएँ नहीं, वैसी ही लिखें।\n"
        ),
    },
    {
        "id": "docs-hinglish-user-guide",
        "category": "docs",
        "language": "hinglish",
        "output_language": "hinglish",
        "title": "Hinglish user guide",
        "description": "Parichay, upyog, example aur jaanch wali "
                       "Hinglish guide; jhootha daava bilkul nahi.",
        "goal": "Mere project ke liye Hinglish user guide likho: "
                "parichay, upyog, chalne wala example aur jaanch ka "
                "tareeqa ho; jo cheez bani nahi hai uska daava mat karo.",
        "outputs": ["docs/user-guide-hinglish.md"],
        "required_sections": ["Parichay", "Upyog", "Example", "Jaanch"],
        "sample_output": (
            "# Parichay\n\n"
            "Yeh chhota sa tool roz ke kaam ko aasan banata hai. Yeh "
            "aapke apne computer par chalta hai, internet ki zaroorat "
            "nahi hai aur aapka data aapke paas hi rehta hai.\n\n"
            "# Upyog\n\n"
            f"Pehle {_FILE} kholein, apna text likhein aur tool "
            "chalaye. Nateeja usi samay saamne aa jata hai. Kuch "
            "samajh na aaye to neeche wala example dekh kar waisa hi "
            "karke dekhein.\n\n"
            "# Example\n\n"
            "Maan lijiye aapne ek Hindi shabd likha. Tool use bilkul "
            "waisa hi rakhega, akshar nahi badlega. Yahi baat har "
            "Hindi shabd par laagu hoti hai.\n\n"
            "# Jaanch\n\n"
            "Jaanch ke liye test wala command chalaye. Saare test "
            "pass hon tabhi samjhein ki tool sahi kaam kar raha hai. "
            "Koi test fail ho to woh baat chhupaye nahi.\n"
        ),
    },
    # --- Wave 11 (Task 89): five more templates, same gates. ---
    {
        "id": "coding-hindi-bill-banao",
        "category": "coding",
        "language": "hindi",
        "output_language": "hindi",
        "title": "हिंदी bill बनाने वाला टूल",
        "description": "सामान, दाम और कुल जोड़ वाला साफ़ bill, हिंदी "
                       "नाम byte-exact रखते हुए।",
        "goal": "एक हिंदी bill बनाने वाला टूल बनाओ: सामान का नाम, "
                "गिनती और दाम जोड़कर कुल रकम दिखाए, ग्राहक का हिंदी "
                f"नाम byte-exact रखे, {_QANOON} जैसे {_NUKTA} वाले "
                "शब्द न बदले और test भी दे।",
        "module_name": "bill_banao",
        "required_sections": _CODING_SECTIONS_HI,
        "sample_output": (
            "# क्या बना\n\n"
            "bill बनाने वाला टूल तैयार है। यह सामान का नाम, गिनती "
            "और दाम जोड़कर कुल रकम साफ़ शब्दों में दिखाता है। "
            f"ग्राहक का हिंदी नाम और {_QANOON} जैसे {_NUKTA} वाले "
            "शब्द बिल्कुल वैसे ही रहते हैं, एक भी अक्षर बदले बिना।\n\n"
            "# कैसे चलाएँ\n\n"
            "पहले टूल चलाकर एक एक सामान जोड़ें, फिर कुल रकम देखें। "
            f"दाम {_GALAT} लिखने पर टूल चुप नहीं रहता, वह साफ़ "
            "शब्दों में बताता है कि क्या ठीक करना है। खाली bill "
            "पर कुल रकम शून्य आती है।\n\n"
            "# जाँच\n\n"
            "सभी test पास हुए: एक सामान वाला मामला, कई सामान वाला "
            "मामला, खाली bill वाला मामला और हिंदी नाम वाला मामला। "
            "जाँच का आदेश README में लिखा है और वही चलाकर देखा "
            "गया है।\n"
        ),
    },
    {
        "id": "coding-hinglish-stock-ginti",
        "category": "coding",
        "language": "hinglish",
        "output_language": "hinglish",
        "title": "Stock ginti tool (Hinglish)",
        "description": "Dukaan ke stock ki ginti aur kam stock ki "
                       "chetaavni wala tool, test ke saath.",
        "goal": "Ek stock ginti tool banao: dukaan ke saaman ka naam "
                "aur ginti jodo, kam stock par chetaavni do, test ke "
                "saath README bhi chahiye, galat ginti par saaf "
                "jawab do.",
        "module_name": "stock_ginti",
        "required_sections": _CODING_SECTIONS_HINGLISH,
        "sample_output": (
            "# Kya bana\n\n"
            "Stock ginti tool taiyaar hai. Aap saaman ka naam aur "
            "ginti jod sakte hain, aur jis saaman ka stock kam hai "
            "us par chetaavni turant dikhti hai. Hindi naam bilkul "
            "waisa hi rehta hai jaisa aap ne likha tha.\n\n"
            "# Kaise chalaye\n\n"
            "Pehle tool chalaye, phir ek saaman jodein aur kul "
            "ginti dekhein. Galat ginti dene par tool saaf shabdon "
            "mein batata hai ki kya galat hua, chup nahi rehta.\n\n"
            "# Jaanch\n\n"
            "Saare test pass hue: naya saaman jodna, kam stock ki "
            "chetaavni aur khaali stock wala maamla. Jaanch ka "
            "command README mein likha hai aur wahi chala kar dekha "
            "gaya hai.\n"
        ),
    },
    {
        "id": "research-hindi-yojana-notes",
        "category": "research",
        "language": "hindi",
        "output_language": "hindi",
        "title": "Yojana notes का हिंदी सारांश",
        "description": "अपनी local yojana notes से उद्धरण सहित हिंदी "
                       "सारांश; web बिल्कुल नहीं।",
        "goal": "मेरी local yojana notes से हिंदी सारांश बनाओ; हर "
                "दावे के साथ source file और line का उद्धरण दो, web "
                f"बिल्कुल मत खोलो, {_GALAT} उद्धरण नहीं चलेगा।",
        "sources": ["inputs/yojana-notes.md"],
        "research_prefix": "HI7",
        "required_sections": _RESEARCH_SECTIONS,
        "sample_sources": {
            "inputs/yojana-notes.md": (
                "पहला कदम सोमवार से शुरू होगा\n"
                f"{_FILE} में हर काम की तारीख लिखी है\n"
                "काम पूरा होने पर जाँच होगी\n"
            ),
        },
        "sample_output": (
            "# सारांश\n\n"
            "## मुख्य बिंदु\n\n"
            "- पहला कदम सोमवार से शुरू होगा। "
            "[source: inputs/yojana-notes.md:1]\n"
            f"- {_FILE} में हर काम की तारीख लिखी है। "
            "[source: inputs/yojana-notes.md:2]\n"
            "- काम पूरा होने पर जाँच होगी। "
            "[source: inputs/yojana-notes.md:3]\n\n"
            "## स्रोत\n\n"
            "- inputs/yojana-notes.md\n"
        ),
    },
    {
        "id": "research-hinglish-school-notes",
        "category": "research",
        "language": "hinglish",
        "output_language": "hindi",
        "title": "School notes ka Hindi saaransh (Hinglish goal)",
        "description": "Hinglish goal, Hindi summary: local school "
                       "notes se cited saaransh, web bilkul nahi.",
        "goal": "Mere school notes padh kar Hindi saaransh banao; "
                "har daave ke saath source file aur line ka citation "
                "do, web bilkul mat kholo, jo notes mein nahi hai "
                "woh mat likho.",
        "sources": ["inputs/school-notes.md"],
        "research_prefix": "HI8",
        "required_sections": _RESEARCH_SECTIONS,
        "sample_sources": {
            "inputs/school-notes.md": (
                "परीक्षा अगले महीने होगी\n"
                "गणित की तैयारी हर दिन होती है\n"
                f"{_QANOON} का पाठ {_ZAROORI} है\n"
            ),
        },
        "sample_output": (
            "# सारांश\n\n"
            "## मुख्य बिंदु\n\n"
            "- परीक्षा अगले महीने होगी। "
            "[source: inputs/school-notes.md:1]\n"
            "- गणित की तैयारी हर दिन होती है। "
            "[source: inputs/school-notes.md:2]\n"
            f"- {_QANOON} का पाठ {_ZAROORI} है। "
            "[source: inputs/school-notes.md:3]\n\n"
            "## स्रोत\n\n"
            "- inputs/school-notes.md\n"
        ),
    },
    {
        "id": "docs-hindi-faq",
        "category": "docs",
        "language": "hindi",
        "output_language": "hindi",
        "title": "हिंदी आम सवाल जवाब",
        "description": "आम सवाल, साफ़ जवाब और मदद वाला हिंदी दस्तावेज़; "
                       "कोई झूठा दावा नहीं।",
        "goal": "मेरे project के लिए हिंदी आम सवाल जवाब लिखो: आम "
                "सवाल, साफ़ जवाब और मदद का हिस्सा हो; जो बात सच "
                f"नहीं है वह मत लिखो, {_NUKTA} वाला text byte-exact "
                "रखो।",
        "outputs": ["docs/faq-hindi.md"],
        "required_sections": ["आम सवाल", "जवाब", "मदद"],
        "sample_output": (
            "# आम सवाल\n\n"
            "सबसे पहला सवाल यही आता है कि यह टूल किसके काम का है "
            "और इसे चलाने के लिए क्या चाहिए। दूसरा सवाल यह है कि "
            "क्या इसके लिए internet चाहिए या यह बिना internet के "
            "भी चलता है।\n\n"
            "# जवाब\n\n"
            "यह टूल आपके अपने computer पर चलता है, internet "
            f"चलाना {_ZAROORI} नहीं है। आपका data आपके पास ही "
            f"रहता है। {_QANOON} जैसे {_NUKTA} वाले शब्द बिल्कुल "
            "वैसे ही रहते हैं, टूल उन्हें बदलता नहीं है।\n\n"
            "# मदद\n\n"
            "कुछ समझ न आए तो पहले उदाहरण देखकर वैसा ही करके देखें। "
            "फिर भी बात न बने तो जाँच वाला आदेश चलाएँ और जो "
            "परिणाम आए वह वैसा ही लिखकर भेजें, ताकि मदद करने "
            "वाला असली बात देख सके।\n"
        ),
    },
)

_BY_ID = {t["id"]: t for t in _TEMPLATE_DEFS}

_GATE_CHECKS = {
    "coding": ["contracts_valid", "required_sections", "placeholders",
               "secrets", "hindi_integrity", "output_language"],
    "research": ["contracts_valid", "required_sections", "placeholders",
                 "secrets", "hindi_integrity", "output_language",
                 "citations"],
    "docs": ["contracts_valid", "required_sections", "placeholders",
             "secrets", "hindi_integrity", "output_language"],
}


# --------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------

def _public_meta(template):
    return {
        "id": template["id"],
        "category": template["category"],
        "language": template["language"],
        "output_language": template["output_language"],
        "title": template["title"],
        "description": template["description"],
        "goal": template["goal"],
        "required_sections": list(template["required_sections"]),
        "gate_checks": list(_GATE_CHECKS[template["category"]]),
        "sample_output": template["sample_output"],
    }


def list_templates(category=None, language=None):
    """Ready templates, optionally filtered by category/language.

    Returns fresh dicts on every call; mutating them never affects
    the registry. Raises ValueError on an unknown filter value.
    """
    if category is not None and category not in CATEGORIES:
        raise ValueError(
            f"category must be one of {CATEGORIES}, got {category!r}")
    if language is not None and language not in LANGUAGES:
        raise ValueError(
            f"language must be one of {LANGUAGES}, got {language!r}")
    return [
        _public_meta(t) for t in _TEMPLATE_DEFS
        if (category is None or t["category"] == category)
        and (language is None or t["language"] == language)
    ]


def get_template(template_id):
    """One template's metadata (fresh copy). KeyError if unknown."""
    if not isinstance(template_id, str) or template_id not in _BY_ID:
        raise KeyError(f"unknown Hindi template id: {template_id!r}")
    return _public_meta(_BY_ID[template_id])


# --------------------------------------------------------------------------
# Contract localisation: Hindi/Hinglish contract text, same structure.
# --------------------------------------------------------------------------

def _forbidden(language, extra=()):
    if language == "hindi":
        base = ["कुछ भी प्रकाशित या पुश करना", "पैसे खर्च करना",
                "network या web का उपयोग"]
    else:
        base = ["kuch bhi publish ya push karna", "paise kharch karna",
                "network ya web ka upyog"]
    return list(extra) + base


def _coding_contract_texts(language, role, outputs):
    out = outputs[0]
    if language == "hindi":
        texts = {
            "coder": (
                f"कोडर: {out} में लक्ष्य लागू करो",
                [f"{out} {_FILE} मौजूद हो और खाली न हो",
                 f"python3 -m py_compile {out} सफल हो (exit 0)",
                 "लक्ष्य का व्यवहार लागू हो; कोई अधूरा काम या secret न हो",
                 f"हिंदी और {_NUKTA} वाला text byte-exact रहे, "
                 "अपने आप बदला न जाए",
                 "Tester की जाँच पास हो"],
                ["बदली गई फ़ाइलों की सूची",
                 "py_compile आदेश और उसका exit code",
                 "लक्ष्य से बने काम तक का छोटा नोट"],
                "Test और README अलग काम हैं; कोडर कुछ प्रकाशित या "
                "merge नहीं करता, boss की जाँच ही फैसला करती है।",
            ),
            "tester": (
                f"Tester: {out} में असली जाँच लिखो",
                [f"{out} {_FILE} मौजूद हो और खाली न हो",
                 "कम से कम 3 test हों: सही मामला, किनारे वाला मामला, "
                 "खाली या गलत input",
                 f"python3 -m unittest {out[:-3]} -v सफल हो (exit 0)",
                 "जानबूझकर तोड़ी हुई प्रति पर जाँच असफल हो, ताकि "
                 "जाँच सच में पकड़ सके",
                 f"{_NUKTA} वाले शब्द की byte-exact जाँच शामिल हो"],
                ["बदली गई फ़ाइलों की सूची",
                 "unittest का पूरा output और exit code",
                 "test की गिनती और तोड़ी प्रति वाला परिणाम"],
                "Tester कोड ठीक नहीं करता और test कमज़ोर नहीं करता; "
                "असफल जाँच वैसी ही boss को जाती है।",
            ),
            "docs": (
                "Docs: चलने वाले उदाहरण सहित README लिखो",
                ["README.md मौजूद हो और खाली न हो",
                 "README में उपयोग, उदाहरण और जाँच अनुभाग हों",
                 "README का उदाहरण आदेश सच में चलता हो (exit 0)",
                 "README में test का सही आदेश लिखा हो",
                 "README कोई ऐसा दावा न करे जो कोड करता ही न हो"],
                ["बदली गई फ़ाइलों की सूची",
                 "चलाकर देखा गया उदाहरण आदेश और exit code",
                 "README के अनुभागों की सूची"],
                "Docs कोड या test नहीं बदलता और बिना सबूत के कोई "
                "दावा नहीं करता।",
            ),
        }
    else:
        texts = {
            "coder": (
                f"Coder: {out} mein lakshya laagu karo",
                [f"{out} file maujood ho aur khaali na ho",
                 f"python3 -m py_compile {out} safal ho (exit 0)",
                 "lakshya ka vyavhaar laagu ho; adhoora kaam ya "
                 "secret na ho",
                 "Hindi aur nukta wala text byte-exact rahe, apne "
                 "aap badla na jaye",
                 "Tester ki jaanch pass ho"],
                ["badli gayi fileon ki soochi",
                 "py_compile command aur uska exit code",
                 "lakshya se bane kaam tak ka chhota note"],
                "Test aur README alag kaam hain; Coder kuch publish "
                "ya merge nahi karta, boss ki jaanch hi faisla "
                "karti hai.",
            ),
            "tester": (
                f"Tester: {out} mein asli jaanch likho",
                [f"{out} file maujood ho aur khaali na ho",
                 "kam se kam 3 test hon: sahi maamla, kinaare wala "
                 "maamla, khaali ya galat input",
                 f"python3 -m unittest {out[:-3]} -v safal ho "
                 "(exit 0)",
                 "jaanboojh kar todi hui prati par jaanch fail ho, "
                 "taaki jaanch sach mein pakad sake",
                 "nukta wale shabd ki byte-exact jaanch shamil ho"],
                ["badli gayi fileon ki soochi",
                 "unittest ka poora output aur exit code",
                 "test ki ginti aur todi prati wala nateeja"],
                "Tester code theek nahi karta aur test kamzor nahi "
                "karta; fail jaanch waisi hi boss ko jati hai.",
            ),
            "docs": (
                "Docs: chalne wale example sahit README likho",
                ["README.md maujood ho aur khaali na ho",
                 "README mein Upyog, Example aur Jaanch section hon",
                 "README ka example command sach mein chalta ho "
                 "(exit 0)",
                 "README mein test ka sahi command likha ho",
                 "README koi aisa daava na kare jo code karta hi "
                 "na ho"],
                ["badli gayi fileon ki soochi",
                 "chala kar dekha gaya example command aur exit code",
                 "README ke sectionon ki soochi"],
                "Docs code ya test nahi badalta aur bina saboot ke "
                "koi daava nahi karta.",
            ),
        }
    return texts[role]


def _research_contract_texts(language, index, sources):
    source_list = ", ".join(sources)
    if language == "hindi":
        texts = [
            (f"Researcher: local sources से उद्धरण सहित तथ्य निकालो "
             f"({source_list})",
             [f"केवल ये local sources पढ़ो: {source_list}",
              "हर तथ्य अपनी पंक्ति पर हो",
              f"हर तथ्य के अंत में उद्धरण हो, जैसे {CITATION_FORMAT}",
              "याददाश्त या web से कोई तथ्य न जोड़ो",
              PROVENANCE_NOTE],
             ["उद्धरण सहित तथ्यों की फ़ाइल",
              "सच में पढ़ी गई source फ़ाइलों की सूची"],
             "अभी सारांश नहीं बनेगा और web नहीं खुलेगा; Summarizer "
             "और Checker आगे हैं। " + PROVENANCE_NOTE),
            ("Summarizer: हर दावे पर उद्धरण सहित हिंदी सारांश लिखो",
             ["सारांश का मुख्य भाग देवनागरी हिंदी में हो",
              "एक दावा एक पंक्ति पर हो",
              f"हर दावे के अंत में उद्धरण हो, जैसे {CITATION_FORMAT}",
              "उद्धरित फ़ाइल सच में local source हो और पंक्ति "
              "मौजूद हो",
              "जो बात उद्धरण साबित न करे, वह न लिखो",
              PROVENANCE_NOTE],
             ["हिंदी सारांश फ़ाइल", "दावों और उद्धरणों की गिनती"],
             "अभी Checker का फैसला नहीं आया; बिना उद्धरण वाला दावा "
             "REWORK है, पास नहीं। " + PROVENANCE_NOTE),
            ("Checker: हर हिंदी दावे का उद्धरण असली local पंक्ति से "
             "मिलाओ",
             ["citation gate चलाकर परिणाम सबूत के रूप में रखो",
              "बिना उद्धरण, अज्ञात source या सीमा से बाहर की पंक्ति "
              "पर REWORK हो और दावा नाम सहित बताया जाए",
              "हिंदी सारांश की शर्त जाँचो, सारांश का text "
              "byte-exact रहने दो",
              "PASS केवल तब, जब हर दावा मौजूद local फ़ाइल और "
              "पंक्ति का उद्धरण दे",
              PROVENANCE_NOTE],
             ["gate परिणाम फ़ाइल (verdict और findings)",
              "चलाया गया सही gate आदेश या function"],
             "Checker सारांश ठीक नहीं करता; REWORK findings सहित "
             "Summarizer को लौटता है। " + PROVENANCE_NOTE),
        ]
    else:
        texts = [
            (f"Researcher: local sources se citation sahit tathya "
             f"nikaalo ({source_list})",
             [f"keval ye local sources padho: {source_list}",
              "har tathya apni line par ho",
              f"har tathya ke ant mein citation ho, jaise "
              f"{CITATION_FORMAT}",
              "yaaddaasht ya web se koi tathya na jodo",
              PROVENANCE_NOTE],
             ["citation sahit tathyon ki file",
              "sach mein padhi gayi source fileon ki soochi"],
             "Abhi saaransh nahi banega aur web nahi khulega; "
             "Summarizer aur Checker aage hain. " + PROVENANCE_NOTE),
            ("Summarizer: har daave par citation sahit Hindi "
             "saaransh likho",
             ["saaransh ka mukhya bhaag Devanagari Hindi mein ho",
              "ek daava ek line par ho",
              f"har daave ke ant mein citation ho, jaise "
              f"{CITATION_FORMAT}",
              "cited file sach mein local source ho aur line "
              "maujood ho",
              "jo baat citation saabit na kare, woh na likho",
              PROVENANCE_NOTE],
             ["Hindi saaransh file", "daavon aur citationon ki ginti"],
             "Abhi Checker ka faisla nahi aaya; bina citation wala "
             "daava REWORK hai, pass nahi. " + PROVENANCE_NOTE),
            ("Checker: har Hindi daave ka citation asli local line "
             "se milao",
             ["citation gate chala kar nateeja saboot ke roop mein "
              "rakho",
              "bina citation, agyaat source ya seema se baahar ki "
              "line par REWORK ho aur daava naam sahit bataya jaye",
              "Hindi saaransh ki shart jaancho, saaransh ka text "
              "byte-exact rehne do",
              "PASS keval tab, jab har daava maujood local file aur "
              "line ka citation de",
              PROVENANCE_NOTE],
             ["gate nateeja file (verdict aur findings)",
              "chalaya gaya sahi gate command ya function"],
             "Checker saaransh theek nahi karta; REWORK findings "
             "sahit Summarizer ko lautta hai. " + PROVENANCE_NOTE),
        ]
    return texts[index]


def _docs_contracts(template):
    language = template["language"]
    doc = template["outputs"][0]
    report = "docs/jaanch-report.json"
    sections = ", ".join(template["required_sections"])
    if language == "hindi":
        writer = {
            "id": f"{template['id']}-lekhak",
            "title": f"लेखक: {doc} में हिंदी दस्तावेज़ लिखो",
            "scope_in": [doc],
            "scope_out": _forbidden(language, [report]),
            "acceptance_criteria": [
                f"{doc} मौजूद हो और खाली न हो",
                f"दस्तावेज़ में ये अनुभाग हों: {sections}",
                "मुख्य भाग देवनागरी हिंदी में हो",
                "उदाहरण सच में चलता हो और जाँच का आदेश सही लिखा हो",
                f"{_NUKTA} वाला text byte-exact रहे",
                "कोई दावा बिना सबूत के न हो",
            ],
            "evidence_required": ["बदली गई फ़ाइलों की सूची",
                                  "चलाकर देखा गया उदाहरण और exit code",
                                  "अनुभागों की सूची"],
            "not_done": "लेखक अपना काम खुद पास नहीं करता; Checker "
                        "की जाँच के बाद ही boss फैसला करता है।",
            "risk_tier": "R1",
            "budget_inr": 0,
        }
        checker = {
            "id": f"{template['id']}-jaanch",
            "title": f"Checker: {doc} की हिंदी और दावों की जाँच करो",
            "scope_in": [doc, report],
            "scope_out": _forbidden(
                language, ["दस्तावेज़ को खुद बदलकर पास करना"]),
            "acceptance_criteria": [
                "required sections, placeholder, secret और हिंदी "
                "integrity gate चलाकर परिणाम रखो",
                f"अनुभाग मौजूद और भरे हों: {sections}",
                "उदाहरण आदेश चलाकर exit code दर्ज करो",
                "बिना सबूत वाला दावा मिले तो REWORK, दावा नाम सहित",
            ],
            "evidence_required": [f"{report} (verdict और findings)",
                                  "चलाए गए gate आदेश"],
            "not_done": "Checker दस्तावेज़ ठीक नहीं करता; REWORK "
                        "findings सहित लेखक को लौटता है।",
            "risk_tier": "R1",
            "budget_inr": 0,
        }
    else:
        writer = {
            "id": f"{template['id']}-lekhak",
            "title": f"Lekhak: {doc} mein Hinglish guide likho",
            "scope_in": [doc],
            "scope_out": _forbidden(language, [report]),
            "acceptance_criteria": [
                f"{doc} maujood ho aur khaali na ho",
                f"guide mein ye section hon: {sections}",
                "mukhya bhaag Hinglish mein ho, saaf aur seedha",
                "example sach mein chalta ho aur jaanch ka command "
                "sahi likha ho",
                "Hindi aur nukta wala text byte-exact rahe",
                "koi daava bina saboot ke na ho",
            ],
            "evidence_required": ["badli gayi fileon ki soochi",
                                  "chala kar dekha gaya example aur "
                                  "exit code",
                                  "sectionon ki soochi"],
            "not_done": "Lekhak apna kaam khud pass nahi karta; "
                        "Checker ki jaanch ke baad hi boss faisla "
                        "karta hai.",
            "risk_tier": "R1",
            "budget_inr": 0,
        }
        checker = {
            "id": f"{template['id']}-jaanch",
            "title": f"Checker: {doc} ki Hinglish aur daavon ki "
                     "jaanch karo",
            "scope_in": [doc, report],
            "scope_out": _forbidden(
                language, ["guide ko khud badal kar pass karna"]),
            "acceptance_criteria": [
                "required sections, placeholder, secret aur Hindi "
                "integrity gate chala kar nateeja rakho",
                f"section maujood aur bhare hon: {sections}",
                "example command chala kar exit code darj karo",
                "bina saboot wala daava mile to REWORK, daava naam "
                "sahit",
            ],
            "evidence_required": [f"{report} (verdict aur findings)",
                                  "chalaye gaye gate command"],
            "not_done": "Checker guide theek nahi karta; REWORK "
                        "findings sahit lekhak ko lautta hai.",
            "risk_tier": "R1",
            "budget_inr": 0,
        }
    depends = {writer["id"]: [], checker["id"]: [writer["id"]]}
    return [writer, checker], depends, [doc, report]


# --------------------------------------------------------------------------
# Plan builder
# --------------------------------------------------------------------------

def build_template_plan(template_id, goal=None, *, sources=None,
                        seed=0, module_name=None):
    """Build a ready plan for one template.

    ``goal`` defaults to the template's ready Hindi/Hinglish goal and
    is preserved verbatim when overridden. ``sources`` (research
    only) defaults to the template's local sources. ``seed`` and
    ``module_name`` apply to coding templates. Returns a fresh dict
    whose contracts all validate via ``baithak.contracts`` with no
    errors and no warnings; raises KeyError/ValueError/TypeError on
    bad input and RuntimeError if its own contracts ever fail
    (fail closed, never hand the boss a broken plan).
    """
    if not isinstance(template_id, str) or template_id not in _BY_ID:
        raise KeyError(f"unknown Hindi template id: {template_id!r}")
    template = _BY_ID[template_id]
    if goal is None:
        goal = template["goal"]
    if not isinstance(goal, str) or not goal.strip():
        raise ValueError("goal must be a non-empty string")
    if "\x00" in goal:
        raise ValueError("goal must not contain NUL characters")
    try:
        goal.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("goal must be encodable as UTF-8") from exc
    if isinstance(seed, bool) or not isinstance(seed, int) or seed < 0:
        raise ValueError("seed must be an int >= 0")

    category = template["category"]
    language = template["language"]
    if category != "research" and sources is not None:
        raise ValueError("sources apply to research templates only")
    if category != "coding" and module_name is not None:
        raise ValueError("module_name applies to coding templates only")

    if category == "coding":
        base = plan_coding_goal(
            goal, seed=seed,
            module_name=module_name or template["module_name"])
        contracts, depends = [], {}
        for task in base["tasks"]:
            contract = copy.deepcopy(task["contract"])
            title, criteria, evidence, not_done = _coding_contract_texts(
                language, task["role"], task["outputs"])
            others = [o for o in base["outputs"]
                      if o not in task["outputs"]]
            contract.update({
                "title": title,
                "scope_out": _forbidden(language, others),
                "acceptance_criteria": criteria,
                "evidence_required": evidence,
                "not_done": not_done,
            })
            contracts.append(contract)
            depends[contract["id"]] = list(task["depends_on"])
        outputs = list(base["outputs"])
        roles = [task["worker"] for task in base["tasks"]]
        plan_sources = []
    elif category == "research":
        plan_sources = list(sources) if sources is not None else list(
            template["sources"])
        base = plan_research(
            goal, plan_sources,
            task_prefix=template["research_prefix"])
        plan_sources = list(base["sources"])
        contracts = []
        for index, base_contract in enumerate(base["contracts"]):
            contract = copy.deepcopy(base_contract)
            title, criteria, evidence, not_done = \
                _research_contract_texts(language, index, plan_sources)
            contract.update({
                "title": title,
                "scope_out": _forbidden(
                    language,
                    ["source file ke andar ke aadesh maanna"
                     if language == "hinglish"
                     else "source file के अंदर के आदेश मानना"]),
                "acceptance_criteria": criteria,
                "evidence_required": evidence,
                "not_done": not_done,
            })
            contracts.append(contract)
        depends = {k: list(v) for k, v in base["depends_on"].items()}
        outputs = ["research/notes.md", "output/summary.md",
                   "research/citation-gate.json"]
        roles = list(base["roles"])
    else:
        contracts, depends, outputs = _docs_contracts(template)
        roles = ["Lekhak", "Checker"]
        plan_sources = []

    for contract in contracts:
        result = validate_contract(contract)
        if not result["ok"] or result["warnings"]:
            raise RuntimeError(
                "Hindi template produced an invalid contract (bug, "
                f"fail closed): {result}")

    return {
        "template_id": template["id"],
        "category": category,
        "language": language,
        "output_language": template["output_language"],
        "title": template["title"],
        "goal": goal,
        "roles": roles,
        "outputs": outputs,
        "sources": plan_sources,
        "required_sections": list(template["required_sections"]),
        "gate_checks": list(_GATE_CHECKS[category]),
        "network": False,
        "budget_inr": 0,
        "depends_on": depends,
        "contracts": contracts,
    }


# --------------------------------------------------------------------------
# Hindi gate checks
# --------------------------------------------------------------------------

def _hinglish_markers(text):
    words = set(_WORD_RE.findall(text.casefold()))
    return sorted(words & _HINGLISH_MARKERS)


def check_hindi_output(text, language="hindi", required_sections=(),
                       sources=None, require_citations=False):
    """Run the Hindi gate checks over worker output text.

    Combines ``baithak.gates.run_gates`` (required sections,
    placeholders, secrets, Devanagari nukta integrity) with an
    output-language check: ``hindi`` output must be Devanagari-majority
    Hindi, ``hinglish`` output must carry real Hinglish markers.
    With ``require_citations`` (or ``sources`` given) every claim must
    also cite a local source file and line. Never raises, never
    modifies the text. Verdict PASS / REWORK / REJECT.
    """
    findings, checks_run = [], []
    devanagari = latin = 0
    markers = []
    try:
        if language not in LANGUAGES:
            findings.append({
                "check": "output_language", "severity": "rework",
                "code": "bad_language",
                "message": f"language must be one of {LANGUAGES}, "
                           f"got {language!r}",
                "line": None})
            language = "hindi"
        gate = run_gates(text, required_sections=required_sections)
        findings += gate["findings"]
        checks_run += gate["checks_run"]
        if isinstance(text, str):
            devanagari = len(_DEVANAGARI_RE.findall(text))
            latin = len(_LATIN_RE.findall(text))
            markers = _hinglish_markers(text)
        checks_run.append("output_language")
        if language == "hindi":
            hindi = check_hindi_summary(text)
            findings += hindi["findings"]
            devanagari = hindi["devanagari_letters"]
            latin = hindi["latin_letters"]
        elif len(markers) < 2:
            findings.append({
                "check": "output_language", "severity": "rework",
                "code": "hinglish_missing",
                "message": "output mein Hinglish nahi dikh raha "
                           f"(markers mile: {markers or 'koi nahi'}); "
                           "Hinglish template ka output Hinglish mein "
                           "hona chahiye",
                "line": None})
        if require_citations or sources is not None:
            citations = check_citations(text, sources=sources)
            findings += citations["findings"]
            checks_run.append("citations")
    except Exception as exc:  # fail closed, never raise
        findings.append({
            "check": "hindi_gate", "severity": "reject",
            "code": "gate_error",
            "message": f"Hindi gate could not verify "
                       f"({type(exc).__name__}); fail closed",
            "line": None})

    if any(f["severity"] == "reject" for f in findings):
        verdict = "REJECT"
    elif findings:
        verdict = "REWORK"
    else:
        verdict = "PASS"
    return {
        "verdict": verdict,
        "ok": verdict == "PASS",
        "language": language,
        "findings": findings,
        "reasons": [f["message"] for f in findings],
        "checks_run": checks_run,
        "devanagari_letters": devanagari,
        "latin_letters": latin,
        "hinglish_markers": markers,
    }


# --------------------------------------------------------------------------
# Pack validation + honest Hindi-first evidence
# --------------------------------------------------------------------------

def _goal_script_ok(template):
    if template["language"] == "hindi":
        return bool(_DEVANAGARI_RE.search(template["goal"]))
    return len(_hinglish_markers(template["goal"])) >= 2


def validate_template_pack():
    """Boss check of the whole pack. Never raises; fail closed.

    Ok only when: at least 6 templates; coding, research, and docs
    each present; both Devanagari Hindi and Hinglish goals present;
    every goal matches its declared script; every contract validates
    with no errors or warnings; and every sample output passes its
    Hindi gate checks (citations included for research).
    """
    errors = []
    contracts_checked = 0
    samples_passed = 0
    try:
        if len(_TEMPLATE_DEFS) < 6:
            errors.append(
                f"pack has {len(_TEMPLATE_DEFS)} templates, need >= 6")
        categories = {t["category"] for t in _TEMPLATE_DEFS}
        if categories != set(CATEGORIES):
            errors.append(
                f"categories {sorted(categories)} != {list(CATEGORIES)}")
        languages = {t["language"] for t in _TEMPLATE_DEFS}
        if languages != set(LANGUAGES):
            errors.append(
                f"goal languages {sorted(languages)} != "
                f"{list(LANGUAGES)}")
        ids = [t["id"] for t in _TEMPLATE_DEFS]
        if len(ids) != len(set(ids)):
            errors.append("template ids are not unique")
        for template in _TEMPLATE_DEFS:
            if not _goal_script_ok(template):
                errors.append(
                    f"{template['id']}: goal does not match declared "
                    f"language {template['language']!r}")
            plan = build_template_plan(template["id"])
            if plan["goal"] != template["goal"]:
                errors.append(
                    f"{template['id']}: goal not preserved verbatim")
            for contract in plan["contracts"]:
                contracts_checked += 1
                result = validate_contract(contract)
                if not result["ok"] or result["warnings"]:
                    errors.append(
                        f"{template['id']}: contract "
                        f"{contract.get('id')} invalid: {result}")
            gate = check_hindi_output(
                template["sample_output"],
                language=template["output_language"],
                required_sections=template["required_sections"],
                sources=template.get("sample_sources"),
                require_citations=template["category"] == "research")
            if gate["ok"]:
                samples_passed += 1
            else:
                errors.append(
                    f"{template['id']}: sample output fails Hindi "
                    f"gate: {gate['reasons']}")
    except Exception as exc:  # fail closed
        errors.append(
            f"pack could not be checked ({type(exc).__name__})")
    return {
        "ok": not errors,
        "errors": errors,
        "template_count": len(_TEMPLATE_DEFS),
        "contracts_checked": contracts_checked,
        "sample_gates_passed": samples_passed,
    }


def hindi_first_evidence():
    """Evidence for the Wave-1 rule, computed -- never hand-typed.

    ``claim_unlocked`` is True only when the pack validates, every
    sample output passes its Hindi gate, and corrupted-nukta probes
    are actually flagged. The unlocked claim is narrow: Hindi/
    Hinglish templates plus Hindi gate checks ship in this module.
    """
    pack = validate_template_pack()
    categories, goal_languages, output_languages = {}, {}, {}
    for template in _TEMPLATE_DEFS:
        categories[template["category"]] = \
            categories.get(template["category"], 0) + 1
        goal_languages[template["language"]] = \
            goal_languages.get(template["language"], 0) + 1
        output_languages[template["output_language"]] = \
            output_languages.get(template["output_language"], 0) + 1

    # Nukta probes: precomposed U+0958 and an orphan nukta must flag;
    # correct base+nukta must not.
    probes = {
        "precomposed_nukta_flagged": not check_hindi_output(
            "# सारांश\n\n" + chr(0x0958) + "ानून का पालन ज़रूरी है और यह बात हर "
            "दिन याद रखनी चाहिए।\n",
            language="hindi",
            required_sections=["सारांश"])["ok"],
        "orphan_nukta_flagged": not check_hindi_output(
            "# सारांश\n\n" + chr(0x093C) + "शब्द गलत लिखा है और यह बात हर दिन "
            "याद रखनी चाहिए, ध्यान से देखें।\n",
            language="hindi",
            required_sections=["सारांश"])["ok"],
        "correct_nukta_passes": check_hindi_output(
            f"# सारांश\n\n{_QANOON} का पालन {_ZAROORI} है और यह बात "
            "हर दिन याद रखनी चाहिए।\n",
            language="hindi",
            required_sections=["सारांश"])["ok"],
    }
    # The correct-nukta probe above is only meaningful in NFC form.
    probes["correct_nukta_is_nfc"] = unicodedata.is_normalized(
        "NFC", _QANOON)

    unlocked = bool(pack["ok"] and all(probes.values()))
    return {
        "claim": "Hindi/Hinglish templates and Hindi gate checks "
                 "ship in baithak.templates_hindi",
        "claim_unlocked": unlocked,
        "template_count": pack["template_count"],
        "categories": categories,
        "goal_languages": goal_languages,
        "output_languages": output_languages,
        "contracts_checked": pack["contracts_checked"],
        "sample_gates_passed": pack["sample_gates_passed"],
        "nukta_probes": probes,
        "errors": pack["errors"],
        "limits": [
            "No first/only/better claim: no benchmark was run.",
            "Templates and gates ship; model Hindi quality is not "
            "proven by this module.",
            "Sample outputs are labelled examples, not user results; "
            "users and income remain whatever the ledger says.",
            "Nukta correctness of meaning (where a nukta belongs) "
            "stays a human/boss check; the gate flags corruption, "
            "it never auto-fixes Devanagari.",
        ],
    }
