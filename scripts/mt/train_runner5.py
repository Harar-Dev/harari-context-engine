"""Fidel sentence MT, 5 epochs - does training longer help?

Why 5: the 3-epoch wide run scored chrF 8.59 (har-am weakest at 4.72).
More passes is the cheapest next hypothesis; same data, same LoRA recipe,
only epochs change, so the comparison is honest.
"""
import subprocess
import sys
import tarfile

sys.path.insert(0, ".")
from train_lora import main as train_main  # noqa: E402

BASE = "facebook/nllb-200-distilled-600M"
DATA = "data/mt_sent_v2"
OUT = "models/harari-mt-sent-lora-e5"

print("== train", flush=True)
rc = train_main([
    "--model", BASE,
    "--data-dir", DATA,
    "--output-dir", OUT,
    "--epochs", "5",
    "--lora-all-linear",
    "--lora-r", "32",
])
if rc:
    raise SystemExit(rc)

print("== predict", flush=True)
rc = train_main([
    "--predict-only",
    "--model", BASE,
    "--adapter-dir", OUT,
    "--data-dir", DATA,
    "--split", "eval",
    "--predictions-out", "results/mt_sent_e5_predictions.txt",
])
if rc:
    raise SystemExit(rc)

print("== evaluate", flush=True)
subprocess.check_call([
    sys.executable, "evaluate.py",
    "--predictions", "results/mt_sent_e5_predictions.txt",
    "--data-dir", DATA,
    "--split", "eval",
    "--out", "results/mt_sent_e5_eval.json",
])

print("== archive", flush=True)
with tarfile.open("artifacts_sent_e5.tgz", "w:gz") as tar:
    tar.add(OUT)
    tar.add("results/mt_sent_e5_predictions.txt")
    tar.add("results/mt_sent_e5_eval.json")
print("DONE", flush=True)
