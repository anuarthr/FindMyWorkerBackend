"""
Writes data/vectors.json: the evaluation texts as vectors, with
multilingual-e5-small, on CPU and without PyTorch.

    python -m users.search_eval.embed <folder with the model>

It is a script for the evaluation, not a part of the app: nothing in the app
imports it, and its packages are in requirements-embed.txt, for an environment
of its own. README.md («Búsqueda por vectores») says where the model comes from.

What the model asks for (its card, https://huggingface.co/intfloat/multilingual-e5-small):

- every text starts with «query: » or «passage: »;
- the vector of a text is the mean of the vectors of its tokens;
- the vector is then scaled to length 1, so that a dot product is the cosine;
- longer texts are cut at 512 tokens.

Each text goes through the model alone. The 8-bit model picks the scale of its
numbers from everything it receives at once, so in a batch the vector of a query
would depend on which queries go with it: measured on the 100 queries, its cosine
with the vector computed alone falls to 0.994.
"""
import argparse
import hashlib
import json
import platform
from datetime import date
from importlib.metadata import version
from pathlib import Path

import numpy as np

from .dataset import load_queries, load_workers
from .vectors import VECTORS_FILE, encode, text_hash, texts_to_embed

REPOSITORY = "Xenova/multilingual-e5-small"
REVISION = "761b726dd34fb83930e26aab4e9ac3899aa1fa78"
# File in the model folder -> SHA-256 that Hugging Face publishes for that revision.
FILES = {
    "model_int8.onnx": "4d24e2bc01a447951524466ef533e52944bf48509e6552810bcee1a2711cb02c",
    "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
}
PACKAGES = ("onnxruntime", "tokenizers", "numpy")
MAX_TOKENS = 512


def check_files(folder):
    """Refuses to go on with a file that is not the one the figures were measured with."""
    for name, expected in FILES.items():
        digest = hashlib.sha256((Path(folder) / name).read_bytes()).hexdigest()
        if digest != expected:
            raise ValueError(f"{name}: SHA-256 {digest}, expected {expected}")


def load_tokenizer(folder):
    from tokenizers import Tokenizer

    return Tokenizer.from_file(str(Path(folder) / "tokenizer.json")).compile()


def load_model(folder):
    """One thread, as many as embed_cost.py measures with."""
    import onnxruntime

    options = onnxruntime.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    return onnxruntime.InferenceSession(
        str(Path(folder) / "model_int8.onnx"), options, providers=["CPUExecutionProvider"],
    )


def embed(text, tokenizer, model):
    """The unit vector of one text, which already carries its prefix."""
    from tokenizers import Truncation

    encoded = tokenizer.encode(text, padding=None, truncation=Truncation(MAX_TOKENS))
    ids = np.array([encoded.ids], dtype=np.int64)
    tokens = model.run(None, {
        "input_ids": ids,
        "attention_mask": np.ones_like(ids),
        "token_type_ids": np.zeros_like(ids),
    })[0][0]
    # With one text there is no padding: every token counts in the mean.
    vector = tokens.mean(axis=0)
    return vector / np.linalg.norm(vector)


def main():
    parser = argparse.ArgumentParser(description="Writes the vectors of the search evaluation.")
    parser.add_argument("folder", help=f"folder with {' and '.join(FILES)}")
    parser.add_argument("--output", type=Path, default=VECTORS_FILE)
    options = parser.parse_args()

    check_files(options.folder)
    tokenizer, model = load_tokenizer(options.folder), load_model(options.folder)
    texts = texts_to_embed(load_workers(), load_queries())
    vectors = {item: embed(text, tokenizer, model) for item, text in texts.items()}
    options.output.write_text(json.dumps({
        "about": "Vectores de los trabajadores y las consultas de la evaluación de la búsqueda. Los "
                 "escribe embed.py; no se editan a mano. text_hashes dice de qué texto sale cada uno: "
                 "si cambia una biografía o una consulta, hay que volver a escribirlos.",
        "model": REPOSITORY,
        "revision": REVISION,
        "files": FILES,
        "original_model": "intfloat/multilingual-e5-small (MIT)",
        "generated_on": date.today().isoformat(),
        "versions": {"python": platform.python_version(), **{name: version(name) for name in PACKAGES}},
        "dimensions": len(next(iter(vectors.values()))),
        "encoding": "float16, little-endian, base64",
        "text_hashes": {item: text_hash(text) for item, text in texts.items()},
        "vectors": {item: encode(vector) for item, vector in vectors.items()},
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(vectors)} vectors in {options.output}")


if __name__ == "__main__":
    main()
