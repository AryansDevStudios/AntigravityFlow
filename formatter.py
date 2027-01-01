import json
import os
import re
import threading
import uuid

_VOCAB_WRITE_LOCK = threading.Lock()
_VOCAB_CACHE_LOCK = threading.Lock()
_VOCAB_CACHE = {
    "key": None,
    "vocab": None,
    "pattern": None,
    "lookup": None,
}

try:
    from db import VOCAB_PATH, DATA_DIR
except ImportError:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    DATA_DIR = os.path.join(BASE_DIR, "data")
    VOCAB_PATH = os.path.join(DATA_DIR, "vocabulary.json")

DEFAULT_VOCABULARY = {
    # Developer & Cloud Acronyms
    "i d m point": "idempotent",
    "idm point": "idempotent",
    "ci cd": "CI/CD",
    "p ninety nine": "p99",
    "p 99": "p99",
    "vllm": "vLLM",
    "awq": "AWQ",
    "k8s": "K8s",
    "grpc": "gRPC",
    "pr": "PR",
    "prs": "PRs",
    "anti gravity": "Antigravity",
    "antigravity flow": "AntigravityFlow",
    "antigravity float": "AntigravityFloat",
    "github actions": "GitHub Actions",
    "npm install": "npm install",
    "npm run dev": "npm run dev",
    "stripe": "Stripe",
    "joi": "Joi",
    "fast attention": "Flash Attention",
    "group query attention": "Grouped Query Attention",
    "fp8": "FP8",
    "b float16": "Bfloat16",
    "bfloat 16": "Bfloat16",
    "smx": "SXM",
    "h100": "H100",
    "h a r": "HAR",
    "har": "HAR",
    "hsr": "HAR",
    "llm": "LLM",
    "llms": "LLMs",
    "json": "JSON",
    "rest api": "REST API",
    "api": "API",
    "apis": "APIs",
    "http": "HTTP",
    "https": "HTTPS",
    "url": "URL",
    "urls": "URLs",
    "sdk": "SDK",
    "sdks": "SDKs",
    "ui": "UI",
    "gui": "GUI",
    "cli": "CLI",
    "ipc": "IPC",
    "sql": "SQL",
    "jwt": "JWT",
    "oauth": "OAuth"
}

def _compile_vocab_matcher(vocab: dict):
    sorted_phrases = sorted(vocab.keys(), key=lambda k: len(str(k).strip()), reverse=True)
    sub_patterns = []
    lookup = {}
    for phrase in sorted_phrases:
        p_str = str(phrase).strip()
        if not p_str:
            continue
        p_low = p_str.lower()
        if p_low in lookup:
            continue
        lookup[p_low] = str(vocab[phrase])
        prefix = r'(?<!\w)' if (p_str[0].isalnum() or p_str[0] == '_') else r'(?:(?<=^)|(?<=[\s(\[{"\'/]))'
        suffix = r'(?!\w)' if (p_str[-1].isalnum() or p_str[-1] == '_') else r'(?=$|[\s.,!?;:\)\]\}"\'/])'
        sub_patterns.append(prefix + re.escape(p_str) + suffix)
    if not sub_patterns:
        return None, lookup
    return re.compile('|'.join(sub_patterns), flags=re.IGNORECASE), lookup


def _write_default_vocabulary():
    os.makedirs(DATA_DIR, exist_ok=True)
    with _VOCAB_WRITE_LOCK:
        tmp_path = f"{VOCAB_PATH}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex[:6]}.tmp"
        try:
            with open(tmp_path, "w", encoding="utf-8") as fw:
                json.dump(DEFAULT_VOCABULARY, fw, indent=2)
            os.replace(tmp_path, VOCAB_PATH)
        except Exception:
            try:
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
            except Exception:
                pass
            raise


def load_vocabulary() -> dict:
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(VOCAB_PATH):
        try:
            _write_default_vocabulary()
        except Exception:
            pass
        return DEFAULT_VOCABULARY.copy()
    abs_vocab = os.path.abspath(VOCAB_PATH)
    try:
        st = os.stat(abs_vocab)
        stat_key = (abs_vocab, st.st_mtime_ns, st.st_size)
    except OSError:
        stat_key = None

    with _VOCAB_CACHE_LOCK:
        if stat_key is not None and _VOCAB_CACHE["key"] == stat_key and _VOCAB_CACHE["vocab"] is not None:
            return dict(_VOCAB_CACHE["vocab"])

    try:
        with open(VOCAB_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError:
        try:
            _write_default_vocabulary()
        except Exception:
            pass
        return DEFAULT_VOCABULARY.copy()
    except Exception:
        return DEFAULT_VOCABULARY.copy()

    if not isinstance(data, dict):
        try:
            _write_default_vocabulary()
        except Exception:
            pass
        data = DEFAULT_VOCABULARY.copy()

    pat, lkp = _compile_vocab_matcher(data)
    try:
        st2 = os.stat(abs_vocab)
        with _VOCAB_CACHE_LOCK:
            _VOCAB_CACHE["key"] = (abs_vocab, st2.st_mtime_ns, st2.st_size)
            _VOCAB_CACHE["vocab"] = dict(data)
            _VOCAB_CACHE["pattern"] = pat
            _VOCAB_CACHE["lookup"] = lkp
    except OSError:
        pass
    return dict(data)

def normalize_numbers_and_metrics(text: str) -> str:
    """Normalizes numbers, technical metrics, currencies, and dates."""
    # 1. Currencies: '99 point 95 dollars' or '99.95 dollars' -> '$99.95'
    text = re.sub(r'\b(\d+)\s*(?:point|\.)\s*(\d{2})\s*(?:dollars?|usd)\b', r'$\1.\2', text, flags=re.IGNORECASE)
    text = re.sub(r'\b(\d+(?:\.\d{1,2})?)\s*(?:dollars?|bucks)\b', r'$\1', text, flags=re.IGNORECASE)
    
    # 2. Latency & Time Metrics: '85 milliseconds' -> '85 ms'
    text = re.sub(r'\b(\d+(?:\.\d+)?)\s*(?:milliseconds?|millisecs?)\b', r'\1 ms', text, flags=re.IGNORECASE)
    text = re.sub(r'\b(\d+(?:\.\d+)?)\s*(?:seconds?|secs?)\b', r'\1 s', text, flags=re.IGNORECASE)
    text = re.sub(r'\b(\d+(?:\.\d+)?)\s*(?:minutes?|mins?)\b', r'\1 min', text, flags=re.IGNORECASE)

    # 3. Memory & Compute Units: '512 megabytes' -> '512 MB', '16 gigabytes' -> '16 GB'
    text = re.sub(r'\b(\d+)\s*(?:megabytes?|mb)\b', r'\1 MB', text, flags=re.IGNORECASE)
    text = re.sub(r'\b(\d+)\s*(?:gigabytes?|gb)\b', r'\1 GB', text, flags=re.IGNORECASE)
    text = re.sub(r'\b(\d+)\s*(?:terabytes?|tb)\b', r'\1 TB', text, flags=re.IGNORECASE)

    # 4. Spoken quotes: 'in quotes <text>' -> '"<text>"'
    text = re.sub(r'\bin quotes\s+([^,.;\n]+)', r'"\1"', text, flags=re.IGNORECASE)

    # 5. Spoken code: 'in code <text>' -> '`<text>`'
    text = re.sub(r'\bin code\s+([^,.;\n]+)', r'`\1`', text, flags=re.IGNORECASE)

    return text

def apply_app_profile(text: str, category: str) -> str:
    """Applies context-sensitive styling depending on the active application."""
    if category == "AI Prompts":
        # Code & Terminal: Format API routes with HTTP verbs in backticks
        text = re.sub(r'(?<!`)\b(POST|GET|PUT|DELETE|PATCH)\s+(\/[a-zA-Z0-9_\-\/]+)\b(?!`)', r'`\1 \2`', text)
        # Standalone API endpoints
        text = re.sub(r'(?<!`)\b(\/(?:api|v\d+)\/[a-zA-Z0-9_\-\/]+)\b(?!`)', r'`\1`', text)
        # Wrap common CLI commands
        text = re.sub(r'(?<!`)\b(npm (?:install|run dev|test|start|build))\b(?!`)', r'`\1`', text)
        text = re.sub(r'(?<!`)\b(git (?:checkout|commit|push|pull|rebase|status))\b(?!`)', r'`\1`', text)
    elif category == "Documents":
        # Spoken bullet markers
        text = re.sub(r'\b(?:bullet point|bullet)\s*(?:\d+)?[:\s]+', '\n• ', text, flags=re.IGNORECASE)
    return text

def clean_punctuation_and_flow(text: str) -> str:
    """Fixes ASR artifacts: glued function words, split questions, missing spaces after prose punctuation, and broken pause-periods."""
    # 1. Glued function words (e.g. thatThis -> that this, ButCan -> But can) without breaking CamelCase/PascalCase identifiers
    text = re.sub(
        r'\b(that|which|who|when|where|but|then|also|just)([A-Z][a-z]+)\b',
        lambda m: f"{m.group(1)} {m.group(2) if m.group(2) == 'I' else m.group(2).lower()}",
        text,
    )

    # 2. Fix split questions caused by acoustic pause before predicate/object
    # e.g., "Can I use this anti-gravity? API itself to get the results of the chat." -> "Can I use this anti-gravity API itself to get the results of the chat?"
    pattern_q = r'(\b(?:can|could|would|should|how|what|why|where|when|is|are|do|does|did)\b[^?!.]+?)\?\s+([A-Za-z0-9][^?!.]+?\.)'
    def repl_q(m):
        f2 = m.group(2).strip()
        if not re.match(r'^(Why|How|What|Where|When|Can|Could|Would|Should|Is|Are|Do|Does|Did)\b', f2, re.IGNORECASE):
            parts = f2.split(maxsplit=1)
            w0 = parts[0]
            rest = parts[1][:-1].strip() if len(parts) > 1 else ''
            if not w0.isupper():
                w0 = w0.lower()
            joined = f'{w0} {rest}'.strip() if rest else w0
            return f'{m.group(1)} {joined}?'
        return m.group(0)
    text = re.sub(pattern_q, repl_q, text, flags=re.IGNORECASE)

    # 3. Ensure space after prose punctuation if missing without breaking filenames (.py), IPs (127.0.0.1), versions (v2.3.0), numbers (1,000), or times (12:30)
    text = re.sub(r'([?!])([A-Za-z])', r'\1 \2', text)
    text = re.sub(r'(?<=[a-z]{4})\.([A-Z][a-z]+)', r'. \1', text)
    text = re.sub(r'([,;])([A-Za-z])', r'\1 \2', text)
    text = re.sub(r'(?<=[A-Za-z]{2}):(?=[A-Za-z])', r': ', text)

    # 4. Remove horizontal spaces directly before punctuation (preserve line breaks)
    text = re.sub(r'[ \t]+([,.:;?!])', r'\1', text)

    # 5. Clean broken mid-clause pause periods (e.g. "like it is. Just. Messing" -> "like it is just messing")
    pattern_pause = r'\b(is|was|are|were|be|been|that|which|if|as|like|because|just|kind of)\.\s+([A-Za-z]+)'
    for _ in range(3):
        text = re.sub(pattern_pause, lambda m: f"{m.group(1)} {m.group(2).lower()}", text)

    # 6. Conjunction soft transitions (e.g. "broken. And some" -> "broken, and some")
    text = re.sub(r'\b([a-z0-9]+)\.\s+(and|or|so)\s+([a-z]+)', r'\1, \2 \3', text, flags=re.IGNORECASE)

    # 7. Fix multiple consecutive periods (except intentional ellipses)
    text = re.sub(r'\.{2,}', '...', text)

    # 8. Collapse extra spaces
    text = re.sub(r'[ \t]+', ' ', text)

    return text.strip()

def apply_vocabulary(text: str, vocab: dict = None) -> str:
    """Replaces custom vocabulary phrases and technical acronyms with their designated casing in a single pass."""
    if not text or not text.strip():
        return text
    if vocab is None:
        load_vocabulary()
        with _VOCAB_CACHE_LOCK:
            cached_pat = _VOCAB_CACHE.get("pattern")
            cached_lkp = _VOCAB_CACHE.get("lookup")
        if cached_pat is not None and cached_lkp:
            return cached_pat.sub(lambda m: cached_lkp.get(m.group(0).lower(), m.group(0)), text)
        vocab = load_vocabulary()
    if not vocab:
        return text

    combined, lookup = _compile_vocab_matcher(vocab)
    if combined is None:
        return text
    return combined.sub(lambda m: lookup.get(m.group(0).lower(), m.group(0)), text)

def apply_voice_commands(text: str, enabled: bool = True) -> str:
    """Applies spoken editing and formatting directives ('scratch that', 'new line', 'new paragraph', 'bullet point')."""
    if not enabled or not text or not text.strip():
        return text

    out = text
    # 1. 'scratch that' / 'delete last sentence': removes the preceding clause/sentence cleanly
    scratch_pat = re.compile(
        r"(?:^|(?<=[.!?\n]))\s*[^.!?\n]*?\b(?:scratch that|delete (?:the )?last sentence)\b[.,;:\s]*",
        flags=re.IGNORECASE,
    )
    for _ in range(4):
        new_out = scratch_pat.sub(" ", out)
        if new_out == out:
            break
        out = new_out

    # 2. Spoken paragraphs, line breaks, and bullets across all applications
    out = re.sub(r"[ \t]*\b(?:new paragraph|next paragraph)\b[.,;:\s]*", "\n\n", out, flags=re.IGNORECASE)
    out = re.sub(r"[ \t]*\b(?:new line|next line)\b[.,;:\s]*", "\n", out, flags=re.IGNORECASE)
    out = re.sub(r"(?:^|(?<=\s)|(?<=\n))\bbullet point\b[:,\s]+", lambda m: "\n• ", out, flags=re.IGNORECASE)
    out = re.sub(r"\n{3,}", "\n\n", out)
    out = re.sub(r"[ \t]+\n", "\n", out)
    out = re.sub(r"\n[ \t]+", "\n", out)
    return out.strip()


def format_transcript(raw_text: str, category: str = "Other Tasks", voice_commands: bool = True) -> str:
    """Formats raw ASR transcript by applying custom vocabulary, acronyms, and voice structure commands."""
    if not raw_text or not raw_text.strip():
        return raw_text
    clean_text = raw_text.strip()
    formatted = apply_vocabulary(clean_text)
    if voice_commands:
        formatted = apply_voice_commands(formatted, enabled=True)
    return formatted


def cleanup_transcript(raw_text: str, category: str = "Other Tasks", voice_commands: bool = True) -> str:
    """Deterministic local cleanup fallback used whenever AI enhancement fails or is unavailable.

    Removes verbal hesitation fillers, stutters, duplicated function words, ASR spacing/pause
    glitches, normalizes spoken units/metrics, applies app formatting, and restores custom vocabulary.
    """
    if not raw_text or not raw_text.strip():
        return raw_text

    text = raw_text.strip()

    # 1. Strip isolated verbal hesitation fillers (um, uh, er, ah, hmm) without touching real words or uppercase acronyms (UM, ER, AH)
    text = re.sub(
        r'(?:^|(?<=[\s,;(]))(?:[Uu]m+|[Uu]h+|[Hh]mm+|[Ee]r+|[Aa]h+)(?:\s*,\s*|\s+(?=[A-Za-z0-9"\'\(\`])|(?=[.?!,;:\)\]]|$))',
        '',
        text,
    )
    text = re.sub(r'^\s*[,;:]+\s*', '', text)
    text = re.sub(r',\s*,+', ',', text)

    # 2. Collapse stutters ('I-I', 'th-the', 'w-we') and accidental repeated short words ('the the')
    text = re.sub(r'\b(I)-I\b', 'I', text, flags=re.IGNORECASE)
    text = re.sub(r'\b([A-Za-z]{1,2})-\1([A-Za-z]{2,})\b', r'\1\2', text, flags=re.IGNORECASE)
    text = re.sub(
        r'\b(the|a|an|is|are|was|were|it|we|you|they|i|to|in|on|of|and|but|or|that|for|with|this|can|will|do|did|have|has|had|so)\s+\1\b',
        r'\1',
        text,
        flags=re.IGNORECASE,
    )

    # 3. Run ASR punctuation, number/metric, app profile, and vocabulary passes
    text = clean_punctuation_and_flow(text)
    text = normalize_numbers_and_metrics(text)
    if category:
        text = apply_app_profile(text, category)
    if voice_commands:
        text = apply_voice_commands(text, enabled=True)
    text = apply_vocabulary(text)
    text = re.sub(r'[ \t]+', ' ', text).strip()

    # 4. Capitalize leading word cleanly unless it looks like an identifier/path/command
    if text:
        first_token = text.split(None, 1)[0]
        is_code_token = (
            first_token.startswith(('`', '/', '\\', '.', '-', 'http'))
            or any(c.isupper() for c in first_token[1:])
            or '_' in first_token
        )
        if not is_code_token and text[0].islower():
            text = text[0].upper() + text[1:]

    return text


_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")
_DEVANAGARI_TOKEN_RE = re.compile(r"[\u0900-\u097F]+")
_HINGLISH_MARKERS = {
    "nahi", "nahin", "haan", "hanji", "kya", "kaise", "kaisa", "kaisi",
    "kyon", "kyunki", "hoon", "hain", "mujhe", "tumhe", "tumhein", "humein",
    "aapko", "aapka", "mera", "meri", "mere", "tumhara", "bhai", "yaar",
    "abhi", "theek", "thik", "achha", "accha", "acha", "bahut", "bohot",
    "lekin", "matlab", "karna", "karo", "raha", "rahi", "rahe", "kahan",
    "yahan", "wahan", "aaj", "kal", "kal", "bhi", "woh", "yeh", "samajh",
}

_DEV_INDEP_VOWELS = {
    "\u0904": "a", "\u0905": "a", "\u0906": "aa", "\u0907": "i", "\u0908": "ee",
    "\u0909": "u", "\u090A": "oo", "\u090B": "ri", "\u090C": "lri", "\u090D": "ae",
    "\u090E": "e", "\u090F": "e", "\u0910": "ai", "\u0911": "o", "\u0912": "o",
    "\u0913": "o", "\u0914": "au", "\u0972": "ae",
}

_DEV_CONSONANTS = {
    "\u0915": "k", "\u0916": "kh", "\u0917": "g", "\u0918": "gh", "\u0919": "ng",
    "\u091A": "ch", "\u091B": "chh", "\u091C": "j", "\u091D": "jh", "\u091E": "n",
    "\u091F": "t", "\u0920": "th", "\u0921": "d", "\u0922": "dh", "\u0923": "n",
    "\u0924": "t", "\u0925": "th", "\u0926": "d", "\u0927": "dh", "\u0928": "n",
    "\u0929": "n", "\u092A": "p", "\u092B": "ph", "\u092C": "b", "\u092D": "bh",
    "\u092E": "m", "\u092F": "y", "\u0930": "r", "\u0931": "r", "\u0932": "l",
    "\u0933": "l", "\u0934": "l", "\u0935": "v", "\u0936": "sh", "\u0937": "sh",
    "\u0938": "s", "\u0939": "h",
    "\u0958": "q", "\u0959": "kh", "\u095A": "gh", "\u095B": "z",
    "\u095C": "d", "\u095D": "dh", "\u095E": "f", "\u095F": "y",
}

_DEV_NUKTA_BASE = {
    "\u0915": "q", "\u0916": "kh", "\u0917": "gh", "\u091C": "z",
    "\u0921": "d", "\u0922": "dh", "\u092B": "f", "\u092F": "y",
}

_DEV_MATRAS = {
    "\u093E": "a", "\u093F": "i", "\u0940": "i", "\u0941": "u", "\u0942": "oo",
    "\u0943": "ri", "\u0944": "ri", "\u0945": "e", "\u0946": "e", "\u0947": "e",
    "\u0948": "ai", "\u0949": "o", "\u094A": "o", "\u094B": "o", "\u094C": "au",
    "\u093A": "o", "\u093B": "oo", "\u094E": "e", "\u094F": "au",
}

_DEV_LABIALS = {"\u092A", "\u092B", "\u092C", "\u092D", "\u092E", "\u095E"}

_DEV_COMMON_WORDS = {
    "मैं": "main", "हूँ": "hoon", "हूं": "hoon", "है": "hai", "हैं": "hain", "हो": "ho",
    "था": "tha", "थी": "thi", "थे": "the", "नहीं": "nahi", "नही": "nahi",
    "हाँ": "haan", "हां": "haan", "जी": "ji", "क्यों": "kyon", "क्योंकि": "kyunki",
    "क्या": "kya", "कैसे": "kaise", "कैसा": "kaisa", "कैसी": "kaisi",
    "कहाँ": "kahan", "कहां": "kahan", "यहाँ": "yahan", "यहां": "yahan",
    "वहाँ": "wahan", "वहां": "wahan", "जब": "jab", "तब": "tab", "अब": "ab", "अभी": "abhi",
    "आज": "aaj", "कल": "kal", "परसों": "parson", "बहुत": "bahut", "थोड़ा": "thoda", "थोड़ी": "thodi",
    "अच्छा": "achha", "अच्छी": "achhi", "अच्छे": "achhe", "ठीक": "theek",
    "भाई": "bhai", "यार": "yaar", "दोस्त": "dost", "सर": "sir",
    "मेरा": "mera", "मेरी": "meri", "मेरे": "mere", "तुम": "tum", "तुम्हारा": "tumhara",
    "तुम्हारी": "tumhari", "आप": "aap", "आपका": "aapka", "आपकी": "aapki", "आपके": "aapke",
    "हम": "hum", "हमारा": "hamara", "हमारी": "hamari", "हमारे": "hamare",
    "मुझे": "mujhe", "तुम्हें": "tumhein", "हमें": "humein", "आपको": "aapko",
    "उनका": "unka", "उनकी": "unki", "उसका": "uska", "उसकी": "uski",
    "इसका": "iska", "इसकी": "iski", "यह": "yeh", "ये": "ye", "वह": "woh", "वो": "wo",
    "लेकिन": "lekin", "मगर": "magar", "और": "aur", "या": "ya", "पर": "par",
    "में": "mein", "से": "se", "को": "ko", "का": "ka", "की": "ki", "के": "ke",
    "ने": "ne", "भी": "bhi", "ही": "hi", "तो": "toh", "तक": "tak", "लिए": "liye",
    "साथ": "saath", "बाद": "baad", "पहले": "pehle", "पास": "paas",
    "कर": "kar", "करना": "karna", "करने": "karne", "करो": "karo", "करें": "karein",
    "रहा": "raha", "रही": "rahi", "रहे": "rahe", "गया": "gaya", "गई": "gayi", "गए": "gaye",
    "आ": "aa", "जा": "ja", "आना": "aana", "जाना": "jaana", "जाऊंगा": "jaaunga",
    "आऊंगा": "aaunga", "देख": "dekh", "देखो": "dekho", "सुन": "sun", "सुनो": "suno",
    "बोल": "bol", "बोलो": "bolo", "बताओ": "batao", "समझ": "samajh", "चलो": "chalo",
    "बात": "baat", "काम": "kaam", "नाम": "naam", "समय": "samay", "वक्त": "waqt",
    "ऑफिस": "office", "मीटिंग": "meeting", "प्रोजेक्ट": "project", "कोड": "code",
    "मैसेज": "message", "फोन": "phone", "कॉल": "call", "वीडियो": "video",
    "ऑडियो": "audio", "फाइल": "file", "फोल्डर": "folder", "ऐप": "app",
    "सिस्टम": "system", "टाइम": "time", "नंबर": "number", "स्कूल": "school",
    "कंप्यूटर": "computer", "लैपटॉप": "laptop", "इंटरनेट": "internet", "कोई": "koi", "कुछ": "kuch",
}


def contains_devanagari(text: str) -> bool:
    """Returns True if text contains any Devanagari Unicode characters."""
    return bool(text and _DEVANAGARI_RE.search(str(text)))


def looks_like_hinglish(text: str) -> bool:
    """Conservative heuristic returning True when Latin text clearly contains Hinglish."""
    words = re.findall(r"[a-zA-Z]+", str(text or "").lower())
    if len(words) < 2:
        return False
    hits = {w for w in words if w in _HINGLISH_MARKERS}
    return len(hits) >= 2 or (len(words) <= 4 and "nahi" in hits)


def _transliterate_devanagari_word(word: str) -> str:
    """Offline fallback Devanagari-to-Hinglish converter with common Hinglish lexicon and schwa deletion."""
    if not word:
        return ""
    if word in _DEV_COMMON_WORDS:
        return _DEV_COMMON_WORDS[word]

    clusters = []
    i = 0
    n = len(word)
    while i < n:
        ch = word[i]
        if ch in _DEV_INDEP_VOWELS:
            v = _DEV_INDEP_VOWELS[ch]
            i += 1
            nasal = False
            visarga = False
            while i < n and word[i] in ("\u0901", "\u0902", "\u0903", "\u093C", "\u093D"):
                if word[i] in ("\u0901", "\u0902"):
                    nasal = True
                elif word[i] == "\u0903":
                    visarga = True
                i += 1
            clusters.append({"kind": "vowel", "base": "", "sound": v, "matra": True, "halant": False, "nasal": nasal, "visarga": visarga})
            continue

        if ch in _DEV_CONSONANTS:
            base_char = ch
            c_sound = _DEV_CONSONANTS[ch]
            i += 1
            if i < n and word[i] == "\u093C":  # Nukta
                c_sound = _DEV_NUKTA_BASE.get(base_char, c_sound)
                i += 1
            # Check explicit standard conjuncts (क्ष, त्र, ज्ञ, श्र) when followed by halant + target
            if i + 1 < n and word[i] == "\u094D":
                pair = base_char + word[i + 1]
                conj_map = {
                    "\u0915\u0937": "ksh",
                    "\u0924\u0930": "tr",
                    "\u091C\u091E": "gy",
                    "\u0936\u0930": "shr",
                }
                if pair in conj_map:
                    c_sound = conj_map[pair]
                    i += 2
                    if i < n and word[i] == "\u093C":
                        i += 1

            halant = False
            matra_sound = ""
            nasal = False
            visarga = False
            if i < n and word[i] == "\u094D":
                halant = True
                i += 1
            elif i < n and word[i] in _DEV_MATRAS:
                matra_sound = _DEV_MATRAS[word[i]]
                i += 1
            while i < n and word[i] in ("\u0901", "\u0902", "\u0903", "\u093C"):
                if word[i] in ("\u0901", "\u0902"):
                    nasal = True
                elif word[i] == "\u0903":
                    visarga = True
                i += 1

            clusters.append({
                "kind": "cons",
                "base": base_char,
                "sound": c_sound,
                "matra": matra_sound,
                "halant": halant,
                "nasal": nasal,
                "visarga": visarga,
            })
            continue

        if ch in ("\u0964", "\u0965"):
            clusters.append({"kind": "raw", "sound": ".", "matra": True, "halant": False, "nasal": False, "visarga": False, "base": ""})
        elif "\u0966" <= ch <= "\u096F":
            clusters.append({"kind": "raw", "sound": str(ord(ch) - 0x0966), "matra": True, "halant": False, "nasal": False, "visarga": False, "base": ""})
        elif ch in ("\u0901", "\u0902"):
            clusters.append({"kind": "raw", "sound": "n", "matra": False, "halant": False, "nasal": False, "visarga": False, "base": ""})
        elif ch == "\u0903":
            clusters.append({"kind": "raw", "sound": "h", "matra": False, "halant": False, "nasal": False, "visarga": False, "base": ""})
        i += 1

    out = []
    total = len(clusters)
    prev_emitted_vowel = False
    for idx, cl in enumerate(clusters):
        if cl["kind"] in ("vowel", "raw"):
            out.append(cl["sound"])
            if cl["nasal"]:
                nxt = clusters[idx + 1] if idx + 1 < total else None
                out.append("m" if (nxt and nxt["base"] in _DEV_LABIALS) else "n")
            if cl["visarga"]:
                out.append("h")
            prev_emitted_vowel = (cl["kind"] == "vowel")
            continue

        out.append(cl["sound"])
        if cl["halant"]:
            prev_emitted_vowel = False
            continue

        if cl["matra"]:
            out.append(cl["matra"])
            emitted_vowel = True
        else:
            is_last = (idx == total - 1)
            nxt = clusters[idx + 1] if idx + 1 < total else None
            nxt2 = clusters[idx + 2] if idx + 2 < total else None
            # Word-final schwa deletion on multi-cluster Hindi words
            if is_last and total > 1:
                emitted_vowel = False
            # Medial schwa deletion when preceded by a full syllable and followed by vowel-marked akshara
            elif idx > 0 and prev_emitted_vowel and nxt and not nxt["halant"] and bool(nxt.get("matra")):
                emitted_vowel = False
            # 4-consonant CVC-CVC word pattern (e.g. matlab)
            elif idx > 0 and prev_emitted_vowel and nxt and not nxt.get("matra") and not nxt["halant"] and nxt2 and not nxt2.get("matra") and (idx + 2 == total - 1):
                emitted_vowel = False
            else:
                out.append("a")
                emitted_vowel = True

        if cl["nasal"]:
            nxt = clusters[idx + 1] if idx + 1 < total else None
            out.append("m" if (nxt and nxt["base"] in _DEV_LABIALS) else "n")
        if cl["visarga"]:
            out.append("h")
        prev_emitted_vowel = emitted_vowel

    return "".join(out)


def transliterate_devanagari_to_hinglish(text: str) -> str:
    """Deterministically transliterates Devanagari characters in text to Hinglish while preserving English words & punctuation."""
    s = str(text or "")
    if not s or not contains_devanagari(s):
        return s

    result = _DEVANAGARI_TOKEN_RE.sub(lambda m: _transliterate_devanagari_word(m.group(0)), s)
    # Collapse awkward doubled space before periods from danda replacement
    result = re.sub(r"\s+\.", ".", result)
    result = re.sub(r"[ \t]+", " ", result).strip()
    if result and result[0].islower() and contains_devanagari(s.lstrip()[:1]):
        result = result[0].upper() + result[1:]
    return result

