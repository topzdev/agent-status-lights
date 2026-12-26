"""Invents voices from a written description with Qwen3-TTS VoiceDesign (Apache 2.0) and reads one pack's lines in each.

Each voice reads every line in one go, so it stays the same person throughout; make_voices.py then cuts the take into lines:
    <TOOLS>/qwen/Scripts/python design_voices.py butler        writes <TOOLS>/takes/butler.wav
    <TOOLS>/venv/Scripts/python make_voices.py jarvis_butler
A voice named after a pack (hal) is that pack's voice: make_voices.py hal

To build the tool folder again (4.5 GB model, needs an NVIDIA card with NEED GB of its memory free):
    uv venv --python 3.12 <TOOLS>/qwen
    uv pip install --python <TOOLS>/qwen/Scripts/python.exe torch torchaudio --index-url https://download.pytorch.org/whl/cu126
    uv pip install --python <TOOLS>/qwen/Scripts/python.exe qwen-tts
    and every file of huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign into <TOOLS>/models/qwen

The descriptions are of made-up people. Do not name or describe a real actor here.
"""
import sys, time

NEED = 4  # GB of free graphics memory before loading the model: 3.6 for the model, the rest to work in

VOICES = {
    "butler": "A calm, refined British man in his forties with a warm, low, smooth voice. Received pronunciation, precise and "
              "unhurried, quietly confident, with a hint of dry humour. Close, clean studio recording.",
    "assistant": "A crisp, articulate British male artificial intelligence in his thirties. Clear mid-low voice, very even and composed, "
                 "polite and efficient, light received pronunciation, subtle wit, slightly quick pace. Clean studio recording.",
    "valet": "An elderly, distinguished British gentleman with a deep, velvety, slightly husky voice. Formal and kind, "
             "gently amused, slow and measured, impeccable received pronunciation. Close, clean studio recording.",
    "friday": "A lively American woman in her twenties with a bright, clear mid-range voice. Quick, friendly and upbeat, a capable helper. Clean studio recording.",
    "hal": "A gentle American man with a quiet, smooth, soft voice. Extremely slow, flat and serene, unsettlingly polite. Clean studio recording.",
    "tars": "A dry American man in his forties with a plain mid-low voice. Completely deadpan, matter of fact, never excited. Clean studio recording.",
    "samantha": "A warm American woman in her thirties with a soft, natural, clear mid-range voice. Relaxed, friendly and sincere. Clean studio recording.",
    "kitt": "A smooth, cultured American male machine voice, mid-range and precise. Confident, clever and a little theatrical. Clean studio recording.",
    "computer": "A neutral American female computer voice. Flat, even and very clear, with no emotion at all. Clean studio recording.",
    "ultron": "A man with a very deep, resonant, cold voice. Slow, theatrical and menacing, quietly mocking. Clean studio recording.",
    "terminator": "A heavy American man with a deep, hard voice. Blunt and emotionless, short clipped sentences. Clean studio recording.",
    "glados": "A cool, clear female machine voice, fairly high. Sing-song intonation, sweetly polite and openly sarcastic. Clean studio recording.",
    "megatron": "An older man with a harsh, gravelly, booming voice. An angry commander who barks every order. Clean studio recording.",
    "cylon": "A male machine voice in a strict monotone. Slow, even and clear, every word separate. Clean studio recording.",
    "dalek": "A man with a shrill, harsh, strained voice. Staccato, agitated shouting, British accent. Clean studio recording.",
    "c3po": "A fussy British man with a high, thin, proper voice. Nervous, fast and worried, very polite and dramatic. Clean studio recording.",
    "k2so": "A British man with a fairly deep, flat voice. Blunt, dry and sarcastic, faintly bored. Clean studio recording.",
    "optimus": "An American man with a very deep, warm, powerful voice. Noble and heroic, slow and dignified. Clean studio recording.",
    "baymax": "A soft-spoken American man with a light, gentle, soothing voice. Very slow, calm and caring, like a kind nurse. Clean studio recording.",
    "robocop": "An American male police officer with a firm, flat mid-low voice. Measured, formal and mechanical in rhythm. Clean studio recording.",
    "giant": "A huge, gentle man with an extremely deep, rumbling voice. Very slow and simple, shy and kind. Clean studio recording.",
}
SEEDS = {"friday": 23, "glados": 11, "megatron": 11, "dalek": 11}  # voices whose first take had wrong words; others use 7


def main(names):
    import psutil, soundfile, torch
    from make_voices import PACKS, TOOLS
    from qwen_tts import Qwen3TTSModel

    psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    torch.set_num_threads(8)
    if (free := torch.cuda.mem_get_info()[0] / 2**30) < NEED:
        sys.exit(f"Only {free:.1f} GB of graphics memory is free; this needs {NEED}. Close something big and try again.")
    start = time.time()
    model = Qwen3TTSModel.from_pretrained(str(TOOLS / "models/qwen"), device_map="cpu", dtype=torch.bfloat16)
    model.model.to("cuda")  # the speech decoder is not part of this, and stays on the processor to save graphics memory
    model.device = torch.device("cuda")
    model.model.speech_tokenizer.model.float()
    print(f"loaded in {time.time() - start:.0f}s", flush=True)
    (TOOLS / "takes").mkdir(exist_ok=True)
    for name in names or VOICES:
        start = time.time()
        torch.manual_seed(SEEDS.get(name, 7))
        pack = next(p for p in PACKS.values() if p["voice"] == f"take/{name}")
        text = "\n\n".join([*pack["lines"].values(), *pack.get("tails", {}).values()])
        wavs, rate = model.generate_voice_design(text=text, language="English", instruct=VOICES[name], max_new_tokens=3072)
        soundfile.write(TOOLS / "takes" / f"{name}.wav", wavs[0], rate)
        print(f"{name}: {len(wavs[0]) / rate:.0f}s of speech in {time.time() - start:.0f}s", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
