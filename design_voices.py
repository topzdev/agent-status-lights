"""Invents voices from a written description with Qwen3-TTS VoiceDesign (Apache 2.0) and reads all of JARVIS's lines in each.

Each voice reads every line in one go, so it stays the same person throughout; make_voices.py then cuts the take into lines:
    <TOOLS>/qwen/Scripts/python design_voices.py butler        writes <TOOLS>/takes/butler.wav
    <TOOLS>/venv/Scripts/python make_voices.py jarvis_butler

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
}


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
        torch.manual_seed(7)
        text = "\n\n".join(PACKS[f"jarvis_{name}"]["lines"].values())
        wavs, rate = model.generate_voice_design(text=text, language="English", instruct=VOICES[name], max_new_tokens=1200)
        soundfile.write(TOOLS / "takes" / f"{name}.wav", wavs[0], rate)
        print(f"{name}: {len(wavs[0]) / rate:.0f}s of speech in {time.time() - start:.0f}s", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
