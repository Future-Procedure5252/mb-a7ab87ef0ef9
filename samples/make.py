"""Voice auditions: Qwen3-TTS designs two hosts, then Qwen and Chatterbox read the same script."""
import json, subprocess, sys, time
from pathlib import Path
import numpy as np, soundfile as sf, torch

torch.set_num_threads(4)
OUT = Path("samples/out"); OUT.mkdir(parents=True, exist_ok=True)
LINES = [
 ("A", "Good morning. It is Wednesday, the twenty-third of December, in Singapore. We start with the train to Johor Bahru."),
 ("B", "The operator of the R T S Link has set the one-way fare at nine dollars from Woodlands North, and nine ringgit from Bukit Chagar."),
 ("A", "So the same number, but not the same price. Nine ringgit is about two dollars eighty."),
 ("B", "Exactly. The ride into Singapore costs less than a third of the ride out. Service is due to begin in February."),
]
REF = "Good evening, and thank you for joining us. Here are the main stories we are following tonight, from Singapore and around the world."
DESC = {
 "A": "A British woman in her forties with a neutral southern English accent. An experienced radio news presenter: calm, warm, natural and conversational, unhurried, with lifelike intonation.",
 "B": "A British man in his forties with a neutral southern English accent. An experienced radio news presenter: calm, low, relaxed and conversational, unhurried, with lifelike intonation.",
}

def finish(parts, sr, name, started):
    gap = np.zeros(int(sr * .3), dtype=np.float32)
    wav = np.concatenate([x for p in parts for x in (np.asarray(p, dtype=np.float32).squeeze(), gap)])
    sf.write("/tmp/x.wav", wav, sr)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", "/tmp/x.wav", "-af", "loudnorm=I=-18", "-ar", "24000", "-b:a", "96k", str(OUT / f"{name}.mp3")], check=True)
    secs = len(wav) / sr; took = time.time() - started
    (OUT / f"{name}.json").write_text(json.dumps({"audio_s": secs, "compute_s": took, "ratio": took / secs}))

if sys.argv[1] == "qwen":
    from qwen_tts import Qwen3TTSModel
    load = lambda m: Qwen3TTSModel.from_pretrained("Qwen/Qwen3-TTS-12Hz-1.7B-" + m, device_map="cpu", dtype=torch.float32)
    torch.manual_seed(7)
    d = load("VoiceDesign"); refs = {}
    for k, v in DESC.items():
        w, sr = d.generate_voice_design(text=REF, language="English", instruct=v)
        refs[k] = (w[0], sr); sf.write(OUT / f"ref_{k}.wav", w[0], sr)
    del d
    m = load("Base")
    pr = {k: m.create_voice_clone_prompt(ref_audio=r, ref_text=REF) for k, r in refs.items()}
    t = time.time(); parts = []
    for s, x in LINES:
        w, sr = m.generate_voice_clone(text=x, language="English", voice_clone_prompt=pr[s]); parts.append(w[0])
    finish(parts, sr, "09-Qwen3-designed-British", t)
else:
    from chatterbox.tts import ChatterboxTTS
    m = ChatterboxTTS.from_pretrained(device="cpu")
    torch.manual_seed(7); t = time.time()
    parts = [m.generate(x, audio_prompt_path=str(OUT / f"ref_{s}.wav"), exaggeration=.5, cfg_weight=.4).cpu().numpy() for s, x in LINES]
    finish(parts, m.sr, "10-Chatterbox-designed-British", t)
