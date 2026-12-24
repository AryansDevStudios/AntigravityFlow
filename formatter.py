import json
import os
import re
import threading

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


def load_vocabulary() -> dict:
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(VOCAB_PATH):
        try:
            tmp_path = f"{VOCAB_PATH}.{os.getpid()}.tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(DEFAULT_VOCABULARY, f, indent=2)
            os.replace(tmp_path, VOCAB_PATH)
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
            if not data or not isinstance(data, dict) or len(data) == 0:
                tmp_path = f"{VOCAB_PATH}.{os.getpid()}.tmp"
                with open(tmp_path, "w", encoding="utf-8") as fw:
                    json.dump(DEFAULT_VOCABULARY, fw, indent=2)
                os.replace(tmp_path, VOCAB_PATH)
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
    except Exception:
        return DEFAULT_VOCABULARY.copy()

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
    """Fixes ASR artifacts: glued words, split questions, missing spaces after punctuation, and broken pause-periods."""
    # 1. Glued words (e.g. thatThis -> that this, ButCan -> But can)
    text = re.sub(r'([a-z])([A-Z][a-z])', r'\1 \2', text)
    # Lowercase second word if preceded by common conjunctions/relative pronouns
    text = re.sub(r'\b(that|which|who|if|as|like|because|then|and|but|or)\s+([A-Z][a-z]+)\b',
                  lambda m: f"{m.group(1)} {m.group(2).lower()}" if m.group(2) not in ['I', 'Google', 'Windows', 'Antigravity'] else m.group(0),
                  text)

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

    # 3. Ensure space after punctuation if missing (e.g. "again.Out" -> "again. Out", "working?Like" -> "working? Like")
    text = re.sub(r'([.?!,;:])([A-Za-z0-9])', r'\1 \2', text)

    # 4. Remove space before punctuation (e.g. "word , " -> "word, ")
    text = re.sub(r'\s+([,.:;?!])', r'\1', text)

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

    # 1. Strip isolated verbal hesitation fillers (um, uh, er, ah, hmm) without touching real words
    text = re.sub(
        r'(?:^|(?<=[\s,;(]))(?:um+|uh+|hmm+|er+|ah+)(?:\s*,\s*|\s+(?=[A-Za-z0-9"\'\(\`])|(?=[.?!,;:\)\]]|$))',
        '',
        text,
        flags=re.IGNORECASE,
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

