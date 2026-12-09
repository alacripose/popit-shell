import json, pathlib, sys
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from piper_corpus import MODELS, PHRASE, REFS, analyze, b3, bfile
OUT = ROOT / "voice_baseline.json"
old = json.loads(OUT.read_text(encoding="utf-8"))
models = []
for name, folder in MODELS.items():
    onnx = ROOT / folder / f"{name}.onnx"
    config = ROOT / folder / f"{name}.onnx.json"
    if not onnx.exists() or not config.exists():
        raise SystemExit(f"model missing: {onnx}")
    meta = json.loads(config.read_text(encoding="utf-8"))
    models.append({"id": name, "onnx": str(onnx.relative_to(ROOT)).replace("\\", "/"), "onnx_digest": bfile(onnx),
                   "config": str(config.relative_to(ROOT)).replace("\\", "/"), "config_digest": bfile(config),
                   "sample_rate": meta.get("audio", {}).get("sample_rate"), "num_speakers": meta.get("num_speakers"),
                   "dataset": meta.get("dataset")})
refs = [analyze(spec) for spec in REFS]
cast_refs = [row for row in refs if row["model"] == "en_US-libritts_r-medium"]
profiles = json.loads((ROOT / "voice_profiles.json").read_text(encoding="utf-8"))["profiles"]
if len(cast_refs) != 12 or len(profiles) != 12:
    raise SystemExit("expected 12 cast references and profiles")
by_f0 = sorted(cast_refs, key=lambda row: (row["f0_median_hz"], row["id"]))
low = sorted(by_f0[:6], key=lambda row: row["f0_median_hz"], reverse=True)
high = sorted(by_f0[6:], key=lambda row: row["f0_median_hz"], reverse=True)
zira = sorted([(key, value) for key, value in profiles.items() if value.get("voice") == "zira"],
              key=lambda item: (-float(item[1].get("pitch", 0) or 0), item[0]))
david = sorted([(key, value) for key, value in profiles.items() if value.get("voice") == "david"],
               key=lambda item: (-float(item[1].get("pitch", 0) or 0), item[0]))
if len(zira) != 6 or len(david) != 6:
    raise SystemExit("expected 6 zira and 6 david profiles")
cast = {}
for (key, profile), ref in list(zip(zira, high)) + list(zip(david, low)):
    cast[key] = ref["id"]
voices = {}
for key, profile in profiles.items():
    ref = next(row for row in refs if row["id"] == cast[key])
    voices[key] = {"source_reference": ref["id"], "model": ref["model"], "speaker": ref["speaker"],
                   "f0_hz": ref["f0_median_hz"], "f0_p10_hz": ref["f0_p10_hz"], "f0_p90_hz": ref["f0_p90_hz"],
                   "centroid_hz": ref["centroid_hz"], "formant_scale": ref["formant_scale"],
                   "breath": ref["breath"], "profile_pitch": profile.get("pitch", 0),
                   "profile_voice": profile.get("voice"),
                   "envelope_voiced": ref["envelope_voiced"], "envelope_unvoiced": ref["envelope_unvoiced"]}
corpus = {"phrase": {"path": str(PHRASE.relative_to(ROOT)).replace("\\", "/"), "digest": bfile(PHRASE),
                      "text": PHRASE.read_text(encoding="utf-8")},
          "models": models,
          "references": [{key: value for key, value in row.items() if not key.startswith("envelope_")} for row in refs],
          "profile_cast": cast}
corpus["digest"] = b3(json.dumps(corpus, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
old["schema"] = "popit.voice-baseline/3"
old["source"].update({"voice_base": "piper-corpus", "corpus_digest": corpus["digest"],
                      "role": "room bed and level reference only"})
old["corpus"] = corpus
old["voices"] = voices
old["profile_cast"] = cast
old["spectrogram"]["derivation"] = "512/256 gives 32/16 ms frames at 16 kHz; each civilian profile uses a Piper corpus reference envelope extracted from real speech, while inverse STFT uses all 257 linear bins"
body = {key: value for key, value in old.items() if key != "digest"}
old["digest"] = b3(json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
OUT.write_text(json.dumps(old, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(json.dumps({"digest": old["digest"], "corpus_digest": corpus["digest"], "models": len(models),
                  "references": len(refs), "voices": len(voices), "cast": cast,
                  "f0": {key: voices[key]["f0_hz"] for key in sorted(voices)}}, indent=2))
