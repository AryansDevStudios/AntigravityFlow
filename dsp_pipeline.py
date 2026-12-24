import numpy as np

class AudioDSP:
    """Stateful, phase-continuous audio DSP pipeline for 16kHz ASR streaming:

    1. Continuous DC Offset Tracking: Exponential IIR baseline tracker eliminates 40ms
       block-to-block DC shifts without coloring low vocal fundamentals.
    2. Stateful FIR Overlap Decimation: Maintains the N-1 sample filter tail and decimation
       phase across 48kHz -> 16kHz chunks so block boundaries never click or drop samples.
    3. Soft-Knee Tanh Limiter: Preserves linear vocal dynamics up to 0.88 and smoothly
       compresses transient plosives before 16-bit PCM quantization.
    """
    def __init__(self, gain: float = 1.35):
        self.gain = float(gain)

        # Precompute 15-tap Hann-windowed sinc low-pass filter for 48kHz -> 16kHz
        # Cutoff frequency fc = 1/3 (7.5kHz Nyquist on 16kHz target)
        N = 15
        fc = 1.0 / 3.0
        n = np.arange(N) - (N - 1) / 2.0
        kernel = np.sinc(2.0 * fc * n) * np.hanning(N)
        self.fir_kernel = (kernel / np.sum(kernel)).astype(np.float32)
        self._fir_len = N
        self._dc_est = None
        self._fir_tail = np.zeros(N - 1, dtype=np.float32)
        self._decim_phase = 0

    def reset(self):
        self._dc_est = None
        self._fir_tail = np.zeros(self._fir_len - 1, dtype=np.float32)
        self._decim_phase = 0

    @staticmethod
    def _soft_limit(samples: np.ndarray, knee: float = 0.88) -> np.ndarray:
        """Linear below knee; smooth asymptotic tanh compression above knee."""
        if len(samples) == 0:
            return samples
        out = samples.copy()
        headroom = 1.0 - knee
        mask = np.abs(out) > knee
        if np.any(mask):
            vals = out[mask]
            signs = np.sign(vals)
            excess = (np.abs(vals) - knee) / headroom
            out[mask] = signs * (knee + headroom * np.tanh(excess))
        return out

    def process(self, mono_samples: np.ndarray, input_rate: int = 48000) -> bytes:
        if mono_samples is None or len(mono_samples) == 0:
            return b""

        # 1. Continuous DC centering across chunks (prevents 40ms step discontinuities)
        raw = np.asarray(mono_samples, dtype=np.float32).reshape(-1)
        blk_mean = float(np.mean(raw))
        if self._dc_est is None:
            self._dc_est = blk_mean
        else:
            self._dc_est = 0.90 * self._dc_est + 0.10 * blk_mean
        mono = raw - np.float32(self._dc_est)

        # 2. Phase-continuous FIR decimation / resampling to 16kHz
        if input_rate == 48000:
            ext = np.concatenate((self._fir_tail, mono))
            filtered = np.convolve(ext, self.fir_kernel, mode='valid')
            downsampled = filtered[self._decim_phase::3]
            self._decim_phase = (self._decim_phase - len(filtered)) % 3
            tail_n = self._fir_len - 1
            if len(ext) >= tail_n:
                self._fir_tail = ext[-tail_n:].copy()
            else:
                self._fir_tail = np.pad(ext, (tail_n - len(ext), 0)).astype(np.float32)
        elif input_rate == 16000:
            downsampled = mono
        elif input_rate > 0:
            target_len = max(1, int(round(len(mono) * 16000.0 / float(input_rate))))
            src_idx = np.linspace(0.0, len(mono) - 1, num=target_len, dtype=np.float32)
            downsampled = np.interp(src_idx, np.arange(len(mono), dtype=np.float32), mono).astype(np.float32)
        else:
            downsampled = mono

        if len(downsampled) == 0:
            return b""

        # 3. Soft-limited linear scaling to 16-bit PCM
        scaled = self._soft_limit(downsampled * self.gain, knee=0.88)
        pcm_16 = np.clip(scaled * 32767.0, -32768, 32767).astype(np.int16)
        return pcm_16.tobytes()
