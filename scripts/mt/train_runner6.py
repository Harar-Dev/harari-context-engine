"""Fidel sentence MT, 8 epochs - does training even longer keep helping?

Why: chrF rose from 8.59 (3 epochs) to 9.89 (5 epochs) on the same split and
recipe, so the model is still underfitting. 8 epochs is the next rung on the
same ladder; everything else stays identical so the comparison is honest.
"""
import subprocess
import sys
import tarfile

sys.path.insert(0, ".")
from train_lora import main as train_main  # noqa: E402

BASE = "facebook/nllb-200-distilled-600M"
DATA = "data/mt_sent_v2"
OUT = "models/harari-mt-sent-lora-e8"

print("== train", flush=True)
rc = train_main([
    "--model", BASE,
    "--data-dir", DATA,
    "--output-dir", OUT,
    "--epochs", "8",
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
    "--predictions-out", "results/mt_sent_e8_predictions.txt",
])
if rc:
    raise SystemExit(rc)

print("== evaluate", flush=True)
subprocess.check_call([
    sys.executable, "evaluate.py",
    "--predictions", "results/mt_sent_e8_predictions.txt",
    "--data-dir", DATA,
    "--split", "eval",
    "--out", "results/mt_sent_e8_eval.json",
])

print("== archive", flush=True)
with tarfile.open("artifacts_sent_e8.tgz", "w:gz") as tar:
    tar.add(OUT)
    tar.add("results/mt_sent_e8_predictions.txt")
    tar.add("results/mt_sent_e8_eval.json")
print("DONE", flush=True)
