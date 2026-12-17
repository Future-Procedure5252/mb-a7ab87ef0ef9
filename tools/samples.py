import asyncio, subprocess, os
from pathlib import Path
import edge_tts
OUT = Path("samples"); OUT.mkdir(exist_ok=True)
F = ("Good morning. Singapore's private home prices rose for a third straight quarter, "
     "according to flash estimates from the Urban Redevelopment Authority released on Wednesday.")
M = ("That's right, and analysts say demand is coming mainly from upgraders, "
     "even as cooling measures stay in place. Let's turn now to the region.")
EDGE = {
 "01-current-SoniaRyan+10": ("en-GB-SoniaNeural", "en-GB-RyanNeural", "+10%"),
 "02-SoniaRyan-normal-speed": ("en-GB-SoniaNeural", "en-GB-RyanNeural", "+0%"),
 "03-AdaOllie-multilingual-GB": ("en-GB-AdaMultilingualNeural", "en-GB-OllieMultilingualNeural", "+0%"),
 "04-AvaAndrew-multilingual-US": ("en-US-AvaMultilingualNeural", "en-US-AndrewMultilingualNeural", "+0%"),
 "05-EmmaBrian-multilingual-US": ("en-US-EmmaMultilingualNeural", "en-US-BrianMultilingualNeural", "+0%"),
 "06-NatashaWilliam-AU": ("en-AU-NatashaNeural", "en-AU-WilliamNeural", "+0%"),
}
async def edge(name, f, m, rate):
    a, b = OUT/"a.mp3", OUT/"b.mp3"
    await edge_tts.Communicate(F, f, rate=rate).save(str(a))
    await edge_tts.Communicate(M, m, rate=rate).save(str(b))
    subprocess.run(["ffmpeg","-y","-loglevel","error","-i",str(a),"-i",str(b),"-filter_complex",
      "[0][1]concat=n=2:v=0:a=1","-b:a","64k",str(OUT/f"{name}.mp3")],check=True)
for k,(f,m,r) in EDGE.items():
    try: asyncio.run(edge(k,f,m,r))
    except Exception as e: print("FAIL",k,e)
try:
    from kokoro import KPipeline
    import soundfile as sf, numpy as np
    for name, lang, fv, mv in [("07-Kokoro-GB-Emma-George","b","bf_emma","bm_george"),
                               ("08-Kokoro-US-Heart-Michael","a","af_heart","am_michael")]:
        p = KPipeline(lang_code=lang)
        aud=[]
        for txt,v in ((F,fv),(M,mv)):
            for _,_,x in p(txt, voice=v): aud.append(np.asarray(x))
            aud.append(np.zeros(8000))
        sf.write("k.wav", np.concatenate(aud), 24000)
        subprocess.run(["ffmpeg","-y","-loglevel","error","-i","k.wav","-b:a","64k",str(OUT/f"{name}.mp3")],check=True)
except Exception as e: print("KOKORO FAIL", e)
for f in (OUT/"a.mp3", OUT/"b.mp3"):
    f.unlink(missing_ok=True)
print(sorted(os.listdir(OUT)))
