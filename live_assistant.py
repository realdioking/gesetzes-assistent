"""
Hört den Ton von TeamSpeak mit (WASAPI-Loopback), erkennt die Sprache lokal mit
faster-whisper und zeigt sofort die passenden Gesetzesabschnitte in einem
Overlay-Fenster (immer im Vordergrund).

  python live_assistant.py --list-devices      Geräte anzeigen
  python live_assistant.py                     Standard-Ausgabegerät mithören
  python live_assistant.py --device 17         bestimmtes Gerät (Nummer aus --list-devices)
  python live_assistant.py --model small       kleineres/schnelleres Modell

Es wird nichts aufgezeichnet oder gespeichert, der Ton wird nur im Speicher verarbeitet.
"""
from __future__ import annotations

import argparse
import itertools
import re
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path

import numpy as np

from law_index import LawIndex, includes_sentence, wants_includes, PARA_RE

TARGET_SR = 16000


# --------------------------------------------------------------------------- CUDA-DLLs (Windows)
def add_cuda_dlls():
    """Macht die per pip installierten cuBLAS/cuDNN-DLLs für faster-whisper auffindbar."""
    try:
        import nvidia  # type: ignore
    except ImportError:
        return
    for base in list(getattr(nvidia, "__path__", [])):
        for sub in ("cublas", "cudnn", "cuda_runtime", "cuda_nvrtc"):
            d = Path(base) / sub / "bin"
            if d.is_dir():
                os.add_dll_directory(str(d))
                os.environ["PATH"] = str(d) + os.pathsep + os.environ["PATH"]


# --------------------------------------------------------------------------- Audio
def list_devices():
    import pyaudiowpatch as pyaudio
    p = pyaudio.PyAudio()
    wasapi = p.get_host_api_info_by_type(pyaudio.paWASAPI)
    print("Nr  | Typ        | Name")
    for i in range(p.get_device_count()):
        d = p.get_device_info_by_index(i)
        if d["hostApi"] != wasapi["index"] or d["maxInputChannels"] < 1:
            continue
        kind = "LOOPBACK " if d.get("isLoopbackDevice") else "Eingang  "
        print(f"{i:<3} | {kind}  | {d['name']}")
    print("\nTipp: Wähle das LOOPBACK-Gerät, über das TeamSpeak ausgibt (z.B. dein Headset).")
    p.terminate()


def open_stream(device_index, on_audio):
    import pyaudiowpatch as pyaudio
    p = pyaudio.PyAudio()
    if device_index is None:
        wasapi = p.get_host_api_info_by_type(pyaudio.paWASAPI)
        dev = p.get_device_info_by_index(wasapi["defaultOutputDevice"])
        if not dev.get("isLoopbackDevice"):
            for lb in p.get_loopback_device_info_generator():
                if dev["name"] in lb["name"]:
                    dev = lb
                    break
            else:
                raise RuntimeError("Kein Loopback-Gerät gefunden. Nutze --list-devices und --device.")
    else:
        dev = p.get_device_info_by_index(device_index)

    rate = int(dev["defaultSampleRate"])
    ch = max(1, int(dev["maxInputChannels"]))
    block = rate // 50  # 20 ms

    def cb(data, frames, t, status):
        a = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
        if ch > 1:
            a = a.reshape(-1, ch).mean(axis=1)
        on_audio(a, rate)
        return (None, pyaudio.paContinue)

    stream = p.open(format=pyaudio.paInt16, channels=ch, rate=rate, input=True,
                    input_device_index=dev["index"], frames_per_buffer=block, stream_callback=cb)
    stream.start_stream()
    return p, stream, dev["name"]


def default_output_id():
    """ID des aktuellen Windows-Standard-Wiedergabegeräts (None, wenn nicht ermittelbar)."""
    try:
        from pycaw.pycaw import AudioUtilities
        sp = AudioUtilities.GetSpeakers()
        # neuere pycaw-Versionen: AudioDevice mit .id, ältere: IMMDevice mit GetId()
        return getattr(sp, "id", None) or sp.GetId()
    except Exception:
        return None


class AudioSource:
    """
    Hört das Standard-Wiedergabegerät mit. Ändert jemand in Windows das Standardgerät
    (z.B. Headset eingesteckt), wird automatisch auf das neue Gerät gewechselt.
    """

    def __init__(self, device_index, on_audio, on_change=None):
        self.device_index, self.on_audio, self.on_change = device_index, on_audio, on_change
        self.p = self.stream = None
        self.name = ""
        self.lock = threading.Lock()

    def start(self):
        with self.lock:
            self._close()
            self.p, self.stream, self.name = open_stream(self.device_index, self.on_audio)
        print(f"Höre mit: {self.name}")
        if self.on_change:
            self.on_change(self.name)
        if self.device_index is None:
            threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        try:
            import comtypes
            comtypes.CoInitialize()
        except Exception:
            return
        last = default_output_id()
        while True:
            time.sleep(2)
            cur = default_output_id()
            if cur and cur != last:
                last = cur
                time.sleep(0.5)  # Windows kurz Zeit geben, das Gerät fertig umzuschalten
                try:
                    with self.lock:
                        self._close()
                        self.p, self.stream, self.name = open_stream(None, self.on_audio)
                    print(f"Standardgerät gewechselt -> {self.name}")
                    if self.on_change:
                        self.on_change(self.name)
                except Exception as e:
                    print(f"[!] Gerätewechsel fehlgeschlagen: {e}")

    def _close(self):
        try:
            if self.stream:
                self.stream.stop_stream()
                self.stream.close()
            if self.p:
                self.p.terminate()
        except Exception:
            pass
        self.p = self.stream = None

    def close(self):
        with self.lock:
            self._close()


def resample(a: np.ndarray, sr: int) -> np.ndarray:
    if sr == TARGET_SR:
        return a
    n = int(len(a) * TARGET_SR / sr)
    return np.interp(np.linspace(0, len(a), n, endpoint=False), np.arange(len(a)), a).astype(np.float32)


STT_BUSY = threading.Event()   # gesetzt, solange Whisper gerade erkennt


class VAD:
    """Silero-Sprach-KI (läuft auf dem Prozessor, ~0,2 ms je 32 ms Ton): erkennt Stimme statt nur Lautstärke,
    damit Spielgeräusche (Motor, Sirenen, Musik) das Satzende nicht verzögern."""
    FRAME = 512

    def __init__(self):
        from faster_whisper.vad import get_vad_model
        self.session = get_vad_model().session
        self.reset()

    def reset(self):
        self.h = np.zeros((1, 1, 128), np.float32)
        self.c = np.zeros((1, 1, 128), np.float32)
        self.ctx = np.zeros(64, np.float32)

    def __call__(self, frame: np.ndarray) -> float:
        x = np.concatenate([self.ctx, frame])[None, :].astype(np.float32)
        out, self.h, self.c = self.session.run(None, {"input": x, "h": self.h, "c": self.c})
        self.ctx = frame[-64:]
        return float(out.ravel()[0])


class Segmenter(threading.Thread):
    """Schneidet den Ton per Sprach-KI in einzelne Fragen und liefert während des Sprechens Zwischenstände."""

    PARTIAL_EVERY = 1.0   # Sekunden: so oft wird beim Sprechen der Zwischenstand erkannt

    def __init__(self, raw_q, utt_q, args, state):
        super().__init__(daemon=True)
        self.raw_q, self.utt_q, self.args, self.state = raw_q, utt_q, args, state

    def run(self):
        a = self.args
        vad = VAD()
        F = VAD.FRAME
        fdur = F / TARGET_SR
        buf = np.zeros(0, np.float32)
        pre = []             # ~0,3 s Vorlauf, damit die erste Silbe nicht fehlt
        speech = []
        speaking = False
        silence = 0.0
        voiced = 0.0
        next_partial = 0.0
        last_data = time.time()
        while True:
            try:
                chunk = self.raw_q.get(timeout=0.05)
                last_data = time.time()
            except queue.Empty:
                # WASAPI-Loopback liefert bei absoluter Stille keine Daten -> als Stille weiterzählen
                if not speaking or time.time() - last_data < 0.05:
                    continue
                chunk = np.zeros(int(0.05 * TARGET_SR), np.float32)
            if self.state["paused"]:
                buf, pre, speech, speaking, silence = np.zeros(0, np.float32), [], [], False, 0.0
                vad.reset()
                continue
            self.state["level"] = float(np.sqrt(np.mean(chunk ** 2)))
            buf = np.concatenate([buf, chunk])
            while len(buf) >= F:
                frame, buf = buf[:F], buf[F:]
                p = vad(frame)
                if not speaking:
                    pre.append(frame)
                    pre = pre[-10:]
                    if p >= a.vad:
                        speaking, speech, silence, voiced = True, list(pre), 0.0, 0.0
                        next_partial = self.PARTIAL_EVERY
                    continue
                speech.append(frame)
                if p >= a.vad - 0.15:          # Hysterese: kurze Atempausen nicht als Ende werten
                    silence = 0.0
                    voiced += fdur
                else:
                    silence += fdur
                length = len(speech) * fdur
                if silence >= a.silence or length >= a.max_len:
                    if voiced >= 0.3:          # Klicks/Geräuschfetzen ignorieren
                        self.utt_q.put(("final", time.time(), np.concatenate(speech)))
                    speech, speaking, pre = [], False, []
                elif a.live and length >= next_partial and voiced >= 0.5 and silence < 0.1 and not STT_BUSY.is_set():
                    next_partial = length + self.PARTIAL_EVERY
                    self.utt_q.put(("partial", time.time(), np.concatenate(speech)))


# --------------------------------------------------------------------------- Spracherkennung + Suche
# Beispielfragen + Fachwörter: Whisper schreibt dann "Paragraph 11 StPO" statt "Paragraph A, STPO"
# (im Test: deutlich weniger Hörfehler bei Gesetzesbegriffen)
WHISPER_PROMPT = ("Prüfungsfragen zu Gesetzen: Definiere Paragraph 11 StPO. Was regelt Paragraph 7 AGB? "
                  "Was beinhaltet Paragraph 1 Absatz 5 BtMG? Strafkatalog, StGB, StVO, StPO, AGB, BtMG, JFG, GeSt, "
                  "Grundgesetz, Dienstanweisung, Absatz, Hafteinheiten, Geldstrafe, FIB, LSPD, Durchsuchungsbeschluss, "
                  "Globale Durchsuchungsbeschlüsse, Untersuchungshaft, Fallüberprüfung, Haftminderung, Hausfriedensbruch, "
                  "Beamtenbeleidigung, Kaution, Verjährung, Notwehr, Sperrzonen, Strafverfolgung, Beschlagnahmung, "
                  "Zivilist, Haftbefehl, geortet, Ortung, Wanted, Defcon, Sicherheitsfreigabe, Hausdurchsuchung, "
                  "Geldwäsche, Einsatzblaulicht, Agent in Training, UC-Dienst.")
PROMPT_ECHO = {re.sub(r"\W", "", x).lower() for x in re.split(r"(?<=[.?:])\s+", WHISPER_PROMPT)}


def clean_transcript(text: str) -> str:
    """Entfernt Whisper-Schleifen wie 'was wir sehen, was wir sehen, was wir sehen …'."""
    text = re.sub(r"(\b.{3,40}?)(?:[\s,.]+\1\b){2,}", r"\1", text.strip(), flags=re.I)
    return text.strip()


QUESTION_START = re.compile(
    r"^(?:(?:und|also|okay|ok|gut|so|dann|jetzt|na|nun|ähm|äh|ja|sag mal)\W+)*"
    r"(was|wer|wem|wen|wessen|wie|wann|wo|woher|wohin|warum|wieso|weshalb|welche\w*|ab wann|ab welche\w*|bis wann|"
    r"seit wann|wozu|womit|wofür|worauf|darf|dürfen|muss|müssen|kann|können|ist|sind|gibt|gilt|braucht|nenn\w*|"
    r"erklär\w*|beschreib\w*|definier\w*|zähl\w*|sag\w* mir|was passiert|unter welche\w*|in welche\w*|"
    r"bei welche\w*|von wem|durch wen|mit welche\w*)\b", re.I)


def is_question(text: str) -> bool:
    """Nur echte Fragen gehen an die KI – nicht jeder Satz, der im TeamSpeak fällt (spart viel Leistung)."""
    t = text.strip().lower()
    if "?" in t or "frage" in t or PARA_RE.search(t):   # "Paragraph 7 StPO" ist auch eine Prüfungsfrage
        return True
    return any(QUESTION_START.match(part.strip(" ,")) for part in re.split(r"[.!:;]\s*", t))


def lower_priority(include_ollama=False):
    """Prozessor-Priorität 'niedriger als normal': das Spiel bekommt immer Vorrang."""
    try:
        import psutil
    except ImportError:
        return
    try:
        psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    except Exception:
        pass
    if include_ollama:
        for p in psutil.process_iter(["name"]):
            name = (p.info["name"] or "").lower()
            if "ollama" in name or "llama-server" in name:   # llama-server = der eigentliche KI-Rechenprozess
                try:
                    if p.nice() != psutil.BELOW_NORMAL_PRIORITY_CLASS:
                        p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
                except Exception:
                    pass


# ---------------------------------------------------------------------------- Leistungsstufen
PROFILE = {
    # whisper: Spracherkennungs-Modell, cpu: Spracherkennung auf dem Prozessor, ai: Ollama-Einstellungen,
    # ai_default: KI beim ersten Start an/aus
    "voll":    {"whisper": "large-v3-turbo", "cpu": False, "ai": {}, "ai_default": True},
    "stark":   {"whisper": "small", "cpu": False, "ai": {"num_gpu": 18, "num_thread": 6}, "ai_default": True},
    "mittel":  {"whisper": "base", "cpu": False, "ai": {"num_gpu": 8, "num_thread": 4}, "ai_default": True},
    # PCs ohne NVIDIA, aber mit kräftigem Prozessor (z. B. AMD-Grafikkarte): genaueres Modell auf 4 Kernen
    "cpu":     {"whisper": "small", "cpu": True, "threads": 4, "ai": {"num_thread": 4}, "ai_default": False},
    "schwach": {"whisper": "base", "cpu": True, "ai": {"num_gpu": 0, "num_thread": 4}, "ai_default": False},
}


def detect_hardware() -> dict:
    hw = {"gpu": "", "vram": 0.0, "ram": 0.0, "cores": os.cpu_count() or 4, "other_gpu": "", "other_vram": 0.0}
    try:
        import subprocess
        out = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5, creationflags=0x08000000).stdout.strip()
        if out:
            name, mem = out.splitlines()[0].rsplit(",", 1)
            hw["gpu"], hw["vram"] = name.strip(), float(mem) / 1024
    except Exception:
        pass
    if not hw["gpu"]:
        # AMD/Intel-Karten: Whisper kann sie nicht nutzen, Ollama (KI) aber oft schon
        try:
            import winreg
            base = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as k:
                for i in range(winreg.QueryInfoKey(k)[0]):
                    try:
                        with winreg.OpenKey(k, winreg.EnumKey(k, i)) as sub:
                            name = winreg.QueryValueEx(sub, "DriverDesc")[0]
                            try:
                                mem = winreg.QueryValueEx(sub, "HardwareInformation.qwMemorySize")[0]
                            except OSError:
                                mem = 0
                            if isinstance(mem, bytes):
                                mem = int.from_bytes(mem, "little")
                            if mem / 1024 ** 3 > hw["other_vram"]:
                                hw["other_gpu"], hw["other_vram"] = name, mem / 1024 ** 3
                    except OSError:
                        continue
        except Exception:
            pass
    try:
        import psutil
        hw["ram"] = psutil.virtual_memory().total / 1024 ** 3
        hw["cores"] = psutil.cpu_count(logical=False) or hw["cores"]
    except Exception:
        pass
    return hw


def auto_stufe(hw: dict) -> str:
    if hw["vram"] >= 7.5:
        return "stark"
    if hw["vram"] >= 4:
        return "mittel"
    if hw["cores"] >= 6 and hw["ram"] >= 12:
        return "cpu"
    return "schwach"


def load_whisper(args, status):
    add_cuda_dlls()
    from faster_whisper import WhisperModel
    try:
        import ctranslate2
        has_gpu = ctranslate2.get_cuda_device_count() > 0
    except Exception:
        has_gpu = False
    if args.cpu or not has_gpu:
        status("Lade Modell (CPU)…")
        return WhisperModel("small" if args.model == "large-v3-turbo" else args.model, device="cpu", compute_type="int8",
                            cpu_threads=args.threads)   # wenige Kerne: das Spiel braucht den Rest
    try:
        status(f"Lade Modell {args.model} (GPU)…")
        m = WhisperModel(args.model, device="cuda", compute_type="int8_float16", cpu_threads=2)
        # Probeläufe: CUDA-Fehler fallen jetzt auf, und die Grafikkarte ist "aufgewärmt",
        # damit schon die erste echte Frage schnell erkannt wird
        t = np.arange(3 * TARGET_SR) / TARGET_SR
        probe = (0.1 * np.sin(2 * np.pi * 220 * t) * np.sin(2 * np.pi * 3 * t)).astype(np.float32)
        for _ in range(2):
            list(m.transcribe(probe, language="de", beam_size=args.beam, initial_prompt=WHISPER_PROMPT,
                              condition_on_previous_text=False, without_timestamps=True,
                                           temperature=0.0, max_new_tokens=160)[0])
        return m
    except Exception as e:
        print(f"[!] GPU nicht nutzbar ({e}) -> wechsle auf CPU mit Modell 'small'")
        status("GPU-Fehler, nutze CPU (small)…")
        return WhisperModel("small", device="cpu", compute_type="int8")


class Worker(threading.Thread):
    def __init__(self, utt_q, ui_q, idx, args, state, mem=None):
        super().__init__(daemon=True)
        self.utt_q, self.ui_q, self.idx, self.args, self.state = utt_q, ui_q, idx, args, state
        self.prev_text, self.prev_time = "", 0.0
        self.ai_q, self.mem = None, mem
        self.qid = 0
        self.next_id = itertools.count(1).__next__

    def status(self, s):
        self.ui_q.put(("status", s))

    def run(self):
        model = load_whisper(self.args, self.status)
        prompt = WHISPER_PROMPT
        self.status("Bereit – höre zu.")
        while True:
            kind, t_end, audio = self.utt_q.get()
            if kind == "partial" and not self.utt_q.empty():
                continue  # veralteter Zwischenstand - es gibt schon neueren Ton
            t0 = time.time()
            STT_BUSY.set()
            try:
                segs, _ = model.transcribe(audio, language="de", beam_size=self.args.beam,
                                           vad_filter=False, initial_prompt=prompt,
                                           condition_on_previous_text=False, without_timestamps=True,
                                           temperature=0.0,
                                           max_new_tokens=min(160, int(len(audio) / TARGET_SR * 8) + 12))
                text = clean_transcript(" ".join(s.text.strip() for s in segs))
                if re.sub(r"\W", "", text).lower() in PROMPT_ECHO:
                    text = ""                     # Whisper hat bei Rauschen nur den Hinweistext nachgeplappert
                text = self.idx.correct(text)     # knapp verhörte Gesetzeswörter geradebiegen
            finally:
                STT_BUSY.clear()
            if len(text) < 4:
                continue
            if kind == "partial":
                # Live-Anzeige, während der Prüfer noch spricht (ohne KI)
                hits = self.idx.search(text, 12)
                self.ui_q.put(("partial", text, hits[: self.args.results], self.idx.answer(text, hits[:3])))
                continue
            # Kurze Nachsätze mit dem vorherigen Satz zusammenfassen ("…und wie viel Haft?")
            query = text
            if t_end - self.prev_time < 6 and len(text.split()) < 7:
                query = self.prev_text + " " + text
            self.prev_text, self.prev_time = text, t_end

            hits = self.idx.search(query, 12)
            quick = self.idx.answer(query, hits[:3])
            dt = time.time() - t0
            self.qid = self.next_id()
            wants = is_question(query) and not exact_answer(query, hits, quick)
            route_answer(self.mem, self.ai_q, self.ui_q, self.state, self.qid, text, query, hits,
                         quick, dt, wants, self.args.results)


def exact_answer(query, hits, quick) -> bool:
    """Antworten, die genau aus dem Strafkatalog kommen und keine KI brauchen."""
    if hits and hits[0][1].get("table") and hits[0][1].get("whole"):
        return True                     # ganzes Strafkatalog-Kapitel: Liste der Taten
    if hits and (hits[0][1].get("notfound") or hits[0][1].get("void")):
        return True                     # genannter Paragraph existiert nicht: keine KI-Fantasie
    return bool(quick and quick[1].get("links") and wants_includes(query))   # "Was beinhaltet …?"


def route_answer(mem, ai_q, ui_q, state, qid, heard, query, hits, quick, dt, wants, n_results=3):
    """Zeigt die Gesetzesstelle und holt die Antwort: bewährte Antwort aus dem Gedächtnis (sofort) oder KI."""
    entry = mem.find(query, hits) if (mem is not None and wants and hits) else None
    if entry is not None and mem.trusted(entry):
        import ai_answer
        mem.asked_again(entry)
        ui_q.put(("result", qid, heard, query, hits[:n_results], quick, dt, False))
        ans = entry["answer"]
        if quick and quick[1].get("links") and includes_sentence(quick[1]) not in ans:   # ältere gemerkte Antworten
            ans = ans.rstrip() + " " + includes_sentence(quick[1])
        ui_q.put(("ai", qid, ans + "\nQuelle: " + ai_answer.source_of(hits), 0.0,
                  {"id": entry["id"], "mem": True, "asked": entry.get("asked", 1), "question": query,
                   "hits": hits, "quick": quick}))
        return
    ask_ai = wants and ai_q is not None and state.get("ai_on", True)
    ui_q.put(("result", qid, heard, query, hits[:n_results], quick, dt, ask_ai))
    if ask_ai:
        ai_q.put((qid, query, hits, quick))


def ai_context(hits, quick):
    """Was die KI bekommt: die sichere Sofort-Antwort als Kernaussage + passende Auszüge (die Stelle dazu zuerst)."""
    if hits and hits[0][1].get("_ref"):
        ctx = hits[:1] if hits[0][1].get("whole") else hits[:2]   # ganzer Paragraph braucht Platz
        key = None if hits[0][1].get("whole") else (quick[0] if quick else None)
        return ctx, key
    if not quick:
        return hits[:4], None
    doc = quick[1]
    ctx = [h for h in hits if h[1] is doc][:1] + [h for h in hits if h[1] is not doc][:2]
    return ctx, quick[0]


class AIWorker(threading.Thread):
    """Lässt die lokale KI (Ollama) aus den Treffern eine Antwort in eigenen Worten formulieren."""

    def __init__(self, ai_q, ui_q, model, extra, preload=True, mem=None):
        super().__init__(daemon=True)
        self.ai_q, self.ui_q, self.model, self.extra, self.preload = ai_q, ui_q, model, extra, preload
        self.mem = mem

    def run(self):
        import ai_answer
        if self.preload:
            ai_answer.warm_up(self.model, self.extra)
            lower_priority(include_ollama=True)
        while True:
            qid, question, hits, quick, *more = self.ai_q.get()
            # Nur die neueste Frage beantworten, ältere überspringen
            while not self.ai_q.empty():
                qid, question, hits, quick, *more = self.ai_q.get_nowait()
            retry = bool(more and more[0])          # Neuversuch nach 👎
            asked_q = question
            t0 = time.time()
            try:
                lower_priority(include_ollama=True)  # falls Ollama den Rechenprozess neu gestartet hat
                ctx, key = ai_context(hits, quick)
                entry = self.mem.find(question, hits) if self.mem is not None else None
                examples = self.mem.examples(hits, exclude=entry) if self.mem is not None else []
                rejected = entry.get("rejected", []) if entry else []
                if rejected and not (hits and hits[0][1].get("whole")):
                    ctx = hits[:5]          # schlecht bewertet -> mehr Gesetzestext anschauen
                stream = lambda txt: self.ui_q.put(("ai", qid, txt, None))
                n_parts = hits[0][1].get("n_parts", 0) if hits and hits[0][1].get("whole") else 0
                max_tok = min(560, 140 + 60 * n_parts) if n_parts > 1 else None   # Platz für alle Absätze
                if n_parts > 1 and not (hits[0][1].get("table")):
                    # ganzer Paragraph: Absatz für Absatz, damit nichts vermischt wird
                    res = ai_answer.ask_paragraph(hits[0][1], on_text=stream, model=self.model, extra=self.extra,
                                                  temperature=0.7 if retry else None)
                else:
                    res = ai_answer.ask(question, ctx, model=self.model, extra=self.extra, key=key,
                                        examples=examples, rejected=rejected, on_text=stream, max_tokens=max_tok)
                if n_parts > 1:
                    pass
                elif retry and res and any(self.mem.same(ai_answer.split_source(res)[0], r) for r in rejected):
                    # wieder dasselbe -> mit mehr Abwechslung und mehr Gesetzestext nochmal
                    res = ai_answer.ask(question, ctx if n_parts > 1 else hits[:6], model=self.model,
                                        extra=self.extra, key=None, examples=examples, rejected=rejected,
                                        on_text=stream, temperature=0.8, max_tokens=max_tok)
                question = asked_q
                if res and quick and quick[1].get("links"):
                    ans, src = ai_answer.split_source(res)
                    res = ans.rstrip() + " " + includes_sentence(quick[1]) + (f"\nQuelle: {src}" if src else "")
                meta = {"question": question, "hits": hits, "quick": quick, "learned": bool(examples or rejected)}
                if res and self.mem is not None:
                    entry = self.mem.record(question, hits, ai_answer.split_source(res)[0], entry, retry=retry)
                    meta.update(id=entry["id"], asked=entry.get("asked", 1))
                self.ui_q.put(("ai", qid, res, time.time() - t0, meta))
            except Exception as e:
                self.ui_q.put(("ai_error", qid, f"{type(e).__name__}: {e}"))


# --------------------------------------------------------------------------- Einstellungen
SETTINGS_FILE = Path(os.environ.get("APPDATA", str(Path.home()))) / "GesetzesAssistent" / "settings.json"


def load_settings() -> dict:
    try:
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_settings(**kw):
    s = load_settings()
    s.update(kw)
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(s, indent=1), encoding="utf-8")


# --------------------------------------------------------------------------- Hotkey
VK_NAMES = {
    "pause": 0x13, "scrolllock": 0x91, "insert": 0x2D, "home": 0x24, "end": 0x23, "pageup": 0x21,
    "pagedown": 0x22, "space": 0x20, "tab": 0x09, "numlock": 0x90, "add": 0x6B, "subtract": 0x6D,
    "multiply": 0x6A, "divide": 0x6F, "decimal": 0x6E, "delete": 0x2E,
}
MOD_NAMES = {"alt": 0x1, "ctrl": 0x2, "strg": 0x2, "shift": 0x4, "win": 0x8}
# Tk-Tastennamen -> unsere Namen
TK_KEYS = {"Pause": "pause", "Scroll_Lock": "scrolllock", "Insert": "insert", "Home": "home", "End": "end",
           "Prior": "pageup", "Next": "pagedown", "space": "space", "Num_Lock": "numlock", "KP_Add": "add",
           "KP_Subtract": "subtract", "KP_Multiply": "multiply", "KP_Divide": "divide",
           "KP_Decimal": "decimal", "Delete": "delete"}
TK_MODIFIER_KEYS = {"Control_L", "Control_R", "Alt_L", "Alt_R", "Shift_L", "Shift_R", "Win_L", "Win_R",
                    "Caps_Lock", "Meta_L", "Meta_R"}


def parse_hotkey(spec: str) -> tuple[int, int]:
    mods, vk = 0, None
    for part in spec.lower().replace(" ", "").split("+"):
        if part in MOD_NAMES:
            mods |= MOD_NAMES[part]
        elif part in VK_NAMES:
            vk = VK_NAMES[part]
        elif len(part) >= 2 and part[0] == "f" and part[1:].isdigit():
            vk = 0x70 + int(part[1:]) - 1                     # F1..F24
        elif part.startswith("num") and part[3:].isdigit():
            vk = 0x60 + int(part[3:])                         # Num0..Num9
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
        else:
            raise ValueError(f"Unbekannte Taste: {part}")
    if vk is None:
        raise ValueError(f"Kein Hauptknopf in '{spec}'")
    return mods, vk


def tk_event_to_spec(ev) -> str | None:
    """Wandelt einen Tastendruck im Fenster in z.B. 'ctrl+alt+p' oder 'f9' um."""
    ks = ev.keysym
    if ks in TK_MODIFIER_KEYS:
        return None
    if re.fullmatch(r"F\d{1,2}", ks):
        key = ks.lower()
    elif ks.startswith("KP_") and ks[3:].isdigit():
        key = "num" + ks[3:]
    elif ks in TK_KEYS:
        key = TK_KEYS[ks]
    elif len(ks) == 1 and ks.isalnum():
        key = ks.lower()
    else:
        return None
    mods = []
    if ev.state & 0x4:
        mods.append("ctrl")
    if ev.state & 0x20000:
        mods.append("alt")
    if ev.state & 0x1:
        mods.append("shift")
    return "+".join(mods + [key])


class GlobalHotkey:
    """Globaler Hotkey über RegisterHotKey (geht auch, wenn das Spiel im Vordergrund ist). Austauschbar."""

    def __init__(self, callback):
        self.callback = callback
        self.thread_id = None
        self.thread = None
        self.spec = ""

    def set(self, spec: str) -> bool:
        import ctypes
        import ctypes.wintypes as wt
        self.stop()
        if not spec:
            self.spec = ""
            return True
        mods, vk = parse_hotkey(spec)  # ValueError bei Unsinn
        ready, res = threading.Event(), {"ok": False}

        def loop():
            user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
            self.thread_id = kernel32.GetCurrentThreadId()
            res["ok"] = bool(user32.RegisterHotKey(None, 1, mods | 0x4000, vk))  # 0x4000 = kein Dauerfeuer
            ready.set()
            if not res["ok"]:
                return
            msg = wt.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0312:  # WM_HOTKEY
                    self.callback()
            user32.UnregisterHotKey(None, 1)

        self.thread = threading.Thread(target=loop, daemon=True)
        self.thread.start()
        ready.wait(2)
        if res["ok"]:
            self.spec = spec
        return res["ok"]

    def stop(self):
        import ctypes
        if self.thread and self.thread.is_alive() and self.thread_id:
            ctypes.windll.user32.PostThreadMessageW(self.thread_id, 0x0012, 0, 0)  # WM_QUIT
            self.thread.join(1)
        self.thread = self.thread_id = None


# --------------------------------------------------------------------------- Overlay
class Overlay:
    def __init__(self, root, idx, ui_q, state, args, ai_q, next_id, hotkey: GlobalHotkey, mem=None):
        self.root, self.idx, self.ui_q, self.state = root, idx, ui_q, state
        self.mem, self.meta, self.args = mem, None, args
        self.ai_q, self.next_id, self.cur, self.hotkey = ai_q, next_id, 0, hotkey
        self.capturing = False
        self.dev_name, self.dev_extra = "", ""
        fs = args.font
        root.title("Gesetzes-Assistent")
        root.attributes("-topmost", True)
        root.attributes("-alpha", args.alpha)
        root.geometry(args.geometry)
        root.configure(bg="#111")

        top = tk.Frame(root, bg="#111")
        top.pack(fill="x")
        self.status = tk.Label(top, text="Starte…", fg="#8a8", bg="#111", font=("Segoe UI", fs - 3), anchor="w")
        self.status.pack(side="left", fill="x", expand=True, padx=6)
        self.level = tk.Canvas(top, width=80, height=10, bg="#222", highlightthickness=0)
        self.level.pack(side="left", padx=4)
        self.keybtn = tk.Button(top, text="⌨ Taste", command=self.start_capture, font=("Segoe UI", fs - 4),
                                bg="#333", fg="#ddd", relief="flat")
        self.keybtn.pack(side="right", padx=(2, 4), pady=2)
        self.aibtn = tk.Button(top, text="", command=self.toggle_ai, font=("Segoe UI", fs - 4),
                               bg="#333", fg="#ddd", relief="flat")
        if ai_q is not None:
            self.aibtn.pack(side="right", padx=2, pady=2)
            self._ai_btn_text()
        self.btn = tk.Button(top, text=self._btn_text(), command=self.toggle, font=("Segoe UI", fs - 4),
                             bg="#333", fg="#ddd", relief="flat")
        self.btn.pack(side="right", padx=2, pady=2)

        self.dev = tk.Label(root, text="", fg="#777", bg="#111", font=("Segoe UI", fs - 5), anchor="w")
        self.dev.pack(fill="x", padx=8)

        self.heard = tk.Label(root, text="", fg="#ffd479", bg="#111", font=("Segoe UI", fs - 1, "italic"),
                              wraplength=10, justify="left", anchor="w")
        self.heard.pack(fill="x", padx=8, pady=(2, 2))

        # Die Antwort - groß und gut lesbar, wird immer vollständig angezeigt
        self.ans = tk.Label(root, text="", fg="#8fffb0", bg="#16241b", font=("Segoe UI", fs + 3, "bold"),
                            wraplength=10, justify="left", anchor="w", padx=10, pady=8)
        self.ans.pack(fill="x", padx=6, pady=(2, 0))
        srcrow = tk.Frame(root, bg="#111")
        srcrow.pack(fill="x", padx=8, pady=(0, 4))
        # Bewertung: 👍 = merken (kommt nächstes Mal sofort), 👎 = KI versucht es sofort nochmal besser
        self.badbtn = tk.Button(srcrow, text="👎", command=lambda: self.rate(False), font=("Segoe UI", fs - 3),
                                bg="#333", fg="#e88", relief="flat", state="disabled")
        self.goodbtn = tk.Button(srcrow, text="👍", command=lambda: self.rate(True), font=("Segoe UI", fs - 3),
                                 bg="#333", fg="#8fffb0", relief="flat", state="disabled")
        if mem is not None:
            self.badbtn.pack(side="right", padx=(2, 0))
            self.goodbtn.pack(side="right", padx=2)
        self.ans_src = tk.Label(srcrow, text="", fg="#888", bg="#111", font=("Segoe UI", fs - 4), anchor="w",
                                wraplength=10, justify="left")
        self.ans_src.pack(side="left", fill="x", expand=True)

        # Eingabefeld zuerst unten andocken, damit es nie abgeschnitten wird
        self.entry = tk.Entry(root, bg="#222", fg="#fff", insertbackground="#fff", font=("Segoe UI", fs),
                              relief="flat")
        self.entry.pack(side="bottom", fill="x", padx=6, pady=6)
        placeholder = "Frage hier tippen + Enter"
        self.entry.insert(0, placeholder)
        self.entry.bind("<FocusIn>", lambda e: self.entry.get() == placeholder and self.entry.delete(0, "end"))
        self.entry.bind("<Return>", self.manual)

        # Gesetzesstellen: vollständiger Text, scrollbar (Mausrad)
        frame = tk.Frame(root, bg="#111")
        frame.pack(fill="both", expand=True)
        sb = tk.Scrollbar(frame)
        sb.pack(side="right", fill="y")
        self.out = tk.Text(frame, bg="#111", fg="#bbb", font=("Segoe UI", fs - 2), wrap="word",
                           relief="flat", padx=8, pady=4, height=6, yscrollcommand=sb.set)
        sb.config(command=self.out.yview)
        self.out.tag_configure("h", foreground="#6cf", font=("Segoe UI", fs - 1, "bold"))
        self.out.pack(side="left", fill="both", expand=True)

        def rewrap(_e=None):
            w = max(200, root.winfo_width() - 30)
            for lbl in (self.heard, self.ans):
                lbl.configure(wraplength=w)
            self.ans_src.configure(wraplength=max(150, w - 110))
        root.bind("<Configure>", rewrap)
        root.bind("<KeyPress>", self.on_key)
        root.after(100, self.poll)

    # ---- Pause / Hotkey
    def _btn_text(self):
        base = "▶ Weiter" if self.state["paused"] else "⏸ Pause"
        return f"{base} ({self.hotkey.spec.upper()})" if self.hotkey.spec else base

    def toggle(self):
        import winsound
        if self.state["paused"]:
            winsound.Beep(1200, 90)            # hoher Ton = hört wieder zu (vor dem Fortsetzen, damit er nicht erkannt wird)
            self.state["paused"] = False
        else:
            self.state["paused"] = True
            winsound.Beep(500, 140)            # tiefer Ton = pausiert
        self.btn.configure(text=self._btn_text())
        self.status.configure(text="⏸ PAUSIERT" if self.state["paused"] else "Höre zu…",
                              fg="#e88" if self.state["paused"] else "#8a8")

    def _ai_btn_text(self):
        self.aibtn.configure(text="🤖 KI an" if self.state["ai_on"] else "🤖 KI aus",
                             fg="#8fffb0" if self.state["ai_on"] else "#e88")

    def toggle_ai(self):
        """KI ein/aus. Aus = Grafikspeicher sofort frei, falls das Spiel ruckelt."""
        import ai_answer
        self.state["ai_on"] = not self.state["ai_on"]
        self._ai_btn_text()
        if self.state["ai_on"]:
            threading.Thread(target=ai_answer.warm_up, args=(self.state["ai_model"], self.state["ai_extra"]),
                             daemon=True).start()
            self.status.configure(text="KI an – wird geladen…", fg="#8a8")
        else:
            threading.Thread(target=ai_answer.unload, args=(self.state["ai_model"],), daemon=True).start()
            self.status.configure(text="KI aus – Grafikspeicher freigegeben, nur Gesetzesstellen", fg="#e88")
        save_settings(ai_on=self.state["ai_on"])

    def start_capture(self):
        self.capturing = True
        self.root.focus_force()
        self.status.configure(text="Drück jetzt die gewünschte Taste/Kombination (Esc = keine Taste)…", fg="#ffd479")

    def on_key(self, ev):
        if not self.capturing:
            return
        if ev.keysym == "Escape":
            spec = ""
        else:
            spec = tk_event_to_spec(ev)
            if spec is None:
                return  # nur Strg/Alt/Shift gedrückt - auf die eigentliche Taste warten
        self.capturing = False
        old = self.hotkey.spec
        try:
            ok = self.hotkey.set(spec)
        except ValueError as e:
            ok, spec = False, str(e)
        if ok:
            save_settings(hotkey=spec)
            if len(spec) == 1 or re.fullmatch(r"shift\+\w", spec or "-"):
                # Normale Taste ohne Strg/Alt: Windows gibt sie dann nicht mehr ans Spiel weiter
                self.status.configure(text=f"Pause-Taste: {spec.upper()} – Achtung: diese Taste geht dann im Spiel "
                                           f"und im Chat nicht mehr! Besser F-Taste oder Strg/Alt+Taste.", fg="#e8a33c")
            else:
                self.status.configure(text=f"Pause-Taste: {spec.upper() or 'keine'} (gespeichert)", fg="#8a8")
        else:
            self.hotkey.set(old)
            self.status.configure(text=f"{spec.upper()} ist belegt/ungültig – andere Taste wählen", fg="#e77")
        self.btn.configure(text=self._btn_text())
        if self.entry.get() == "":
            self.entry.insert(0, "Frage hier tippen + Enter")
        return "break"

    # ---- Anzeige
    def manual(self, _e=None):
        q = self.entry.get().strip()
        if not q:
            return
        t0 = time.time()
        hits = self.idx.search(q, 12)
        qid = self.next_id()
        quick = self.idx.answer(q, hits[:3])
        wants = not exact_answer(q, hits, quick)
        route_answer(self.mem, self.ai_q, self.ui_q, self.state, qid, q, q, hits, quick,
                     time.time() - t0, wants, 3)

    def _rating(self, on: bool):
        st = "normal" if on else "disabled"
        self.goodbtn.configure(state=st, bg="#333")
        self.badbtn.configure(state=st, bg="#333")

    def rate(self, good: bool):
        m = self.meta
        if not m or "id" not in m or self.mem is None:
            return
        e = self.mem.rate(m["id"], good)
        self._rating(False)
        if good:
            self.goodbtn.configure(bg="#245a33")
            self.status.configure(text="👍 Gemerkt – kommt beim nächsten Mal sofort.", fg="#8fffb0")
            return
        self.badbtn.configure(bg="#5a2424")
        if self.ai_q is not None and self.state["ai_on"]:
            self.ans.configure(fg="#bbbbbb")
            self.ans_src.configure(text="👎 KI versucht es nochmal besser…", fg="#e8a33c")
            self.ai_q.put((self.cur, m["question"], m["hits"], m["quick"], True))
        else:
            self.status.configure(text="👎 Gemerkt – wird beim nächsten Mal neu beantwortet (KI ist gerade aus).",
                                  fg="#e8a33c")
        if e is not None:
            self.meta = None

    def show(self, qid, heard, query, hits, quick, dt, ask_ai=False):
        self.cur = qid
        self.meta = None
        self._rating(False)
        self.heard.configure(text=f"„{heard}“")
        if quick:
            self.ans.configure(text=quick[0], fg="#e6e6e6")
            src = f"Gesetzesstelle: {quick[1]['book']} · {quick[1]['title']}"
        else:
            self.ans.configure(text="Nichts gefunden.", fg="#e6e6e6")
            src = ""
        if ask_ai:
            src += "   ·   KI-Antwort kommt…"
        elif quick and quick[1].get("table") and quick[1].get("whole"):
            src += "   ·   Strafen genau aus dem Strafkatalog"
        elif quick and quick[1].get("void"):
            src = f"Gesetzesstelle: {quick[1]['book']} · entfallen"
        elif quick and quick[1].get("notfound"):
            src = "Bitte Paragraph/Gesetz prüfen"
        elif quick and quick[1].get("links") and wants_includes(query):
            src += "   ·   genau aus dem Strafkatalog"
        elif self.ai_q is None or not self.state["ai_on"]:
            src += "   ·   (KI aus – nur Gesetzesstelle)"
        else:
            src += "   ·   (keine Frage erkannt – KI nicht gestartet)"
        self.ans_src.configure(text=src, fg="#888")
        self.out.delete("1.0", "end")
        for sc, d in hits:
            head = " · ".join(x for x in (d["book"], d["title"]) if x)
            self.out.insert("end", f"{head}\n", "h")
            self.out.insert("end", d["text"] + (f"\n→ Enthält bereits: {d['enthaelt']}" if d.get("enthaelt") else "")
                            + (f"\n→ Nicht zusammen mit: {d['nicht_mit']}" if d.get("nicht_mit") else "") + "\n\n")
        self.out.yview_moveto(0)
        self.status.configure(text=f"Erkannt + gesucht in {dt:.2f}s", fg="#8a8")

    def show_partial(self, text, hits, quick):
        self.cur = 0  # alte KI-Antwort nicht mehr hineinschreiben lassen
        self.meta = None
        self._rating(False)
        self.heard.configure(text=f"„{text} …“")
        if quick:
            self.ans.configure(text=quick[0], fg="#bbbbbb")
            self.ans_src.configure(text=f"Vorab: {quick[1]['book']} · {quick[1]['title']}   ·   Prüfer spricht noch…",
                                   fg="#888")
        self.out.delete("1.0", "end")
        for sc, d in hits:
            head = " · ".join(x for x in (d["book"], d["title"]) if x)
            self.out.insert("end", f"{head}\n", "h")
            self.out.insert("end", d["text"] + (f"\n→ Enthält bereits: {d['enthaelt']}" if d.get("enthaelt") else "")
                            + (f"\n→ Nicht zusammen mit: {d['nicht_mit']}" if d.get("nicht_mit") else "") + "\n\n")
        self.out.yview_moveto(0)
        self.status.configure(text="🎙 Höre Frage…", fg="#ffd479")

    def on_ai(self, qid, text, dt, meta=None):
        if qid != self.cur:
            return  # veraltete Antwort einer früheren Frage
        import ai_answer
        answer, source = ai_answer.split_source(text or "")
        if dt is None:                       # Zwischenstand beim Streamen
            self.ans.configure(text=answer, fg="#8fffb0")
            return
        if text is None:
            self.ans_src.configure(text="KI hat nicht geantwortet – oben steht die Gesetzesstelle.", fg="#c96")
        elif text == "":
            self.ans.configure(text="– keine Prüfungsfrage erkannt –", fg="#777")
            self.ans_src.configure(text="")
        else:
            self.ans.configure(text=answer, fg="#8fffb0")
            meta = meta or {}
            if meta.get("mem"):
                how = f"🧠 aus dem Gedächtnis (bewährt, {meta.get('asked', 1)}x gefragt)"
            else:
                how = f"KI-Antwort in {dt:.1f}s" + ("  ·  🧠 mit Gelerntem" if meta.get("learned") else "")
            self.ans_src.configure(text=(f"Quelle: {source}   ·   " if source else "") + how, fg="#888")
            if "id" in meta:
                self.meta = meta
                self._rating(True)

    def poll(self):
        try:
            while True:
                msg = self.ui_q.get_nowait()
                kind = msg[0]
                if kind == "status":
                    self.status.configure(text=msg[1])
                elif kind == "device":
                    self.dev_name = msg[1]
                    self.dev.configure(text=f"🎧 {msg[1]}" + (f"   ·   {self.dev_extra}" if self.dev_extra else ""))
                elif kind == "device_extra":
                    self.dev_extra = msg[1]
                    self.dev.configure(text=(f"🎧 {self.dev_name}   ·   " if self.dev_name else "") + msg[1])
                elif kind == "result":
                    self.show(*msg[1:])
                elif kind == "partial":
                    self.show_partial(*msg[1:])
                elif kind == "ai":
                    self.on_ai(*msg[1:])
                elif kind == "ai_error" and msg[1] == self.cur:
                    self.ans_src.configure(text=f"KI nicht erreichbar ({msg[2][:120]}) – oben steht die Gesetzesstelle.",
                                           fg="#e77")
                elif kind == "toggle":
                    self.toggle()
        except queue.Empty:
            pass
        lv = 0 if self.state["paused"] else min(1.0, self.state.get("level", 0) * 15)
        self.level.delete("all")
        self.level.create_rectangle(0, 0, int(80 * lv), 10, fill="#5c5" if lv < 0.8 else "#c55", width=0)
        self.root.after(100, self.poll)


# --------------------------------------------------------------------------- main
def main():
    settings = load_settings()
    ap = argparse.ArgumentParser(description="TeamSpeak-Gesetzes-Assistent")
    ap.add_argument("--list-devices", action="store_true")
    ap.add_argument("--device", type=int,
                    help="Nur nötig, wenn TeamSpeak NICHT über das Standard-Wiedergabegerät läuft (Nr. aus --list-devices)")
    ap.add_argument("--hotkey", default=settings.get("hotkey", "ctrl+alt+p"),
                    help="Pause-Taste, z.B. f9, pause, ctrl+alt+p ('' = keine). Lässt sich auch im Overlay über '⌨ Taste' ändern.")
    ap.add_argument("--no-ai", action="store_true", help="Keine KI-Antwort, nur die Gesetzesstelle anzeigen")
    ap.add_argument("--leistung", choices=["auto", "schwach", "cpu", "mittel", "stark", "spar", "voll"],
                    default=settings.get("leistung", "auto"),
                    help="auto (Standard) = passend zum PC. schwach/mittel/stark = Spielmodus für schwache, mittlere, "
                         "starke PCs. voll = schnellste Antworten, nur ohne Spiel sinnvoll")
    ap.add_argument("--ai-model", default=settings.get("ai_model"),
                    help="Ollama-Modell für die Antworten (Standard: gemma3:4b)")
    ap.add_argument("--model", default=None,
                    help="Whisper-Modell: small (Spielmodus), large-v3-turbo (genauer, mehr Grafikspeicher), base")
    ap.add_argument("--live", action="store_true", default=None,
                    help="Frage schon während des Sprechens anzeigen (kostet mehr Leistung)")
    ap.add_argument("--cpu", action="store_true", help="Ohne Grafikkarte laufen")
    ap.add_argument("--beam", type=int, default=1, help="1 = am schnellsten, 5 = etwas genauer")
    ap.add_argument("--silence", type=float, default=0.5, help="Sekunden Sprechpause = Frage zu Ende")
    ap.add_argument("--max-len", type=float, default=15.0, help="Spätestens nach so vielen Sekunden auswerten")
    ap.add_argument("--vad", type=float, default=0.5,
                    help="Wie sicher die Sprach-KI sein muss, dass gesprochen wird (0.3 = empfindlicher, 0.7 = strenger)")
    ap.add_argument("--results", type=int, default=3)
    ap.add_argument("--font", type=int, default=13)
    ap.add_argument("--alpha", type=float, default=0.92)
    ap.add_argument("--geometry", default="600x720+40+40")
    args = ap.parse_args()
    hw = detect_hardware()
    if args.leistung == "spar":
        args.leistung = "stark"
    stufe = args.leistung if args.leistung != "auto" else auto_stufe(hw)
    prof = PROFILE[stufe]
    spar = stufe != "voll"
    if args.model is None:
        args.model = prof["whisper"]
    if prof["cpu"]:
        args.cpu = True
    args.threads = prof.get("threads", 2)
    ai_extra = dict(prof["ai"])
    if prof["cpu"] and hw["other_vram"] >= 6 and "num_gpu" in ai_extra:
        ai_extra.pop("num_gpu")              # AMD-Karte: Ollama darf sie selbst nutzen
    if args.live is None:
        args.live = not spar
    hw_text = (f"{hw['gpu']} ({hw['vram']:.0f} GB)" if hw["gpu"] else
               f"{hw['other_gpu']} ({hw['other_vram']:.0f} GB, nur für die KI)" if hw["other_gpu"] and hw["other_vram"] >= 2
               else "keine NVIDIA-Grafikkarte") + \
              f", {hw['ram']:.0f} GB RAM, {hw['cores']} Kerne"

    if args.list_devices:
        list_devices()
        return

    idx = LawIndex()
    print(f"{len(idx.docs)} Gesetzesabschnitte geladen.")
    from gedaechtnis import Memory
    mem = Memory()
    n_mem, n_ok = mem.stats()
    print(f"Gedächtnis: {n_mem} Fragen gemerkt, {n_ok} davon bewährt")

    lower_priority()
    # bei schwachen PCs ist die KI standardmäßig aus (über den Knopf einschaltbar)
    state = {"paused": False, "level": 0.0, "ai_on": settings.get("ai_on", prof["ai_default"])}
    raw_q, utt_q, ui_q = queue.Queue(), queue.Queue(), queue.Queue()
    next_id = itertools.count(1).__next__

    # KI-Antworten in eigenen Worten: kostenlose lokale KI über Ollama
    ai_q, ai_off_reason = None, ""
    if not args.no_ai:
        import ai_answer
        model = ai_answer.model_name(args.ai_model)
        ai_answer.KEEP_ALIVE = "10m" if spar else "60m"
        state["ai_model"], state["ai_extra"] = model, ai_extra
        ok, why = ai_answer.available(model)
        if ok:
            ai_q = queue.Queue()
            if state["ai_on"]:
                AIWorker(ai_q, ui_q, model, ai_extra, mem=mem).start()
            else:
                AIWorker(ai_q, ui_q, model, ai_extra, preload=False, mem=mem).start()
            print(f"KI-Antworten: {'an' if state['ai_on'] else 'aus (im Overlay einschaltbar)'} (lokal, {model})")
        else:
            print(f"KI-Antworten: aus – {why}")
            ai_off_reason = why

    def on_audio(a, sr):
        raw_q.put(resample(a, sr))

    # Ohne --device: immer das Windows-Standard-Wiedergabegerät (folgt auch Wechseln)
    audio = AudioSource(args.device, on_audio, on_change=lambda n: ui_q.put(("device", n)))
    audio.start()

    Segmenter(raw_q, utt_q, args, state).start()
    print(f"PC: {hw_text}")
    print(f"Leistungsstufe: {stufe}{' (automatisch)' if args.leistung == 'auto' else ''} – Whisper {args.model} "
          f"auf {'Prozessor' if args.cpu else 'Grafikkarte'}, KI {'an' if state['ai_on'] else 'aus'}")
    ui_q.put(("device_extra", f"Leistungsstufe {stufe} · {hw_text}"))
    worker = Worker(utt_q, ui_q, idx, args, state, mem=mem)
    worker.ai_q, worker.next_id = ai_q, next_id
    worker.start()

    hotkey = GlobalHotkey(lambda: ui_q.put(("toggle",)))
    try:
        if hotkey.set(args.hotkey):
            print(f"Pause-Taste: {args.hotkey.upper() or 'keine'}")
            if len(args.hotkey) == 1:
                print(f"[!] Die Taste {args.hotkey.upper()} geht im Spiel und im Chat nicht mehr, solange das Programm läuft. "
                      "Im Overlay über '⌨ Taste' besser eine F-Taste oder Strg/Alt+Taste wählen.")
        else:
            print(f"[!] Taste {args.hotkey} ist schon belegt – im Overlay über '⌨ Taste' eine andere wählen")
    except ValueError as e:
        print(f"[!] {e}")

    root = tk.Tk()
    Overlay(root, idx, ui_q, state, args, ai_q, next_id, hotkey, mem=mem)
    if ai_q is None and not args.no_ai:
        ui_q.put(("status", f"Ohne KI: {ai_off_reason}"))
    try:
        root.mainloop()
    finally:
        hotkey.stop()
        audio.close()


if __name__ == "__main__":
    main()
