import re
import threading


class TranscriptAccumulator:
    """Accumulates multi-clause streaming transcriptions from Antigravity language server.

    The server finalizes utterances clause-by-clause with isFinal=True.
    Preserves all finalized segments, merges trailing partial text, and deduplicates
    repeated boundary words when segments split across speech pauses.
    """
    def __init__(self):
        self.finalized_segments = []
        self.current_partial = ""
        self.lock = threading.Lock()

    def reset(self):
        with self.lock:
            self.finalized_segments.clear()
            self.current_partial = ""

    def process_message(self, msg: dict):
        if not isinstance(msg, dict):
            return
        if "transcription" not in msg:
            return

        t_data = msg["transcription"]
        raw_text = t_data.get("text", "")
        if not raw_text:
            return

        text = raw_text.strip()
        is_final = t_data.get("isFinal", False)

        with self.lock:
            if is_final:
                if text:
                    self.finalized_segments.append(text)
                self.current_partial = ""
            else:
                self.current_partial = text

    def finalize_current(self):
        """Moves any pending partial transcription into finalized_segments so subsequent
        stream segments (e.g. across speech pauses) cannot overwrite it.
        """
        with self.lock:
            if self.current_partial:
                if not self.finalized_segments or self.finalized_segments[-1] != self.current_partial:
                    self.finalized_segments.append(self.current_partial)
                self.current_partial = ""

    @staticmethod
    def _norm_tok(token: str) -> str:
        return re.sub(r"^[^\w]+|[^\w]+$", "", token or "").lower()

    @classmethod
    def merge_segments(cls, segments: list) -> str:
        """Joins clause segments cleanly while deduplicating repeated boundary words."""
        merged_words = []
        for seg in segments or []:
            words = [w for w in str(seg or "").strip().split() if w]
            if not words:
                continue
            if not merged_words:
                merged_words.extend(words)
                continue

            max_k = min(len(merged_words), len(words), 6)
            overlap = 0
            for k in range(max_k, 0, -1):
                tail_norm = [cls._norm_tok(w) for w in merged_words[-k:]]
                head_norm = [cls._norm_tok(w) for w in words[:k]]
                if not all(tail_norm) or tail_norm != head_norm:
                    continue
                # Avoid false positives on single short function words like "the"/"is"/"to"
                if k == 1 and len(tail_norm[0]) < 6:
                    continue
                overlap = k
                break

            if overlap > 0:
                # Prefer trailing form if new boundary token carries stronger punctuation/capitalization
                if len(words[overlap - 1]) > len(merged_words[-1]):
                    merged_words[-1] = words[overlap - 1]
                merged_words.extend(words[overlap:])
            else:
                merged_words.extend(words)

        return " ".join(merged_words).strip()

    def get_full_text(self) -> str:
        with self.lock:
            all_parts = list(self.finalized_segments)
            if self.current_partial:
                all_parts.append(self.current_partial)
            return self.merge_segments(all_parts)
