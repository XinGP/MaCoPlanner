import hashlib
import json
import math
from bisect import bisect_left
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode()
    ).hexdigest()


def file_hash(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


TYPES = ("proc", "safe", "param", "rel")


def window_pages(pages, encoder, size=512, overlap=64):
    require(
        type(size) is int and type(overlap) is int and 0 <= overlap < size,
        "bad token window",
    )
    result = []
    for page in pages:
        text = page["text"]
        tokens = encoder.encode_ordinary(text)
        if not tokens:
            continue
        decoded, offsets = encoder.decode_with_offsets(tokens)
        require(decoded == text, "tokenizer does not round-trip source text")
        # A BPE token can end inside a UTF-8 character. Cut only at the
        # first token offset for a character so the text and token spans agree.
        offsets.append(len(text))
        start = 0
        while start < len(tokens):
            end = bisect_left(offsets, offsets[min(len(tokens), start + size)])
            require(end > start, "token window too small for a complete character")
            a, b = offsets[start], offsets[end]
            result.append(
                {
                    "manual_sha256": page["manual_sha256"],
                    "page": page["page"],
                    "text_sha256": page["text_sha256"],
                    "start": a,
                    "end": b,
                    "token_start": start,
                    "token_end": end,
                    "text": text[a:b],
                }
            )
            if end == len(tokens):
                break
            following = bisect_left(offsets, offsets[max(start + 1, end - overlap)])
            if following == start:
                # With a tiny stride the overlap target may still be inside
                # the first character. Advance by one character.
                following = bisect_left(offsets, offsets[start] + 1, lo=start + 1)
            start = following
    return result


def decomposition_prompt(task):
    import json

    return json.dumps(
        {
            "instruction": "Decompose the task into up to one query string per evidence type. "
            "Return a JSON object with keys proc, safe, param, rel. Use null for an absent need.",
            "task_instruction": task["instruction"],
            "initial_state": task["initial_state"],
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )


def subqueries(value):
    require(
        isinstance(value, dict) and set(value) == set(TYPES),
        "invalid query decomposition schema",
    )
    require(
        all(v is None or type(v) is str and v.strip() for v in value.values()),
        "invalid subquery value",
    )
    return {k: v.strip() for k, v in value.items() if v is not None}


class LocalE5:
    def __init__(self, path, files):
        import torch
        from transformers import AutoModel, AutoTokenizer

        root = Path(path)
        required = {
            "config.json",
            "model.safetensors",
            "tokenizer.json",
            "tokenizer_config.json",
        }
        require(
            required <= set(files)
            and set(files) == {p.name for p in root.iterdir() if p.is_file()},
            "model snapshot file set is not frozen",
        )
        for name, sha in files.items():
            p = root / name
            require(
                p.resolve().parent == root.resolve()
                and p.is_file()
                and file_hash(p) == sha,
                f"bad E5 file hash: {name}",
            )
        self.torch = torch
        self.model = AutoModel.from_pretrained(
            root, local_files_only=True, trust_remote_code=False, use_safetensors=True
        )
        self.model.eval()
        self.tokenizer = AutoTokenizer.from_pretrained(
            root, local_files_only=True, trust_remote_code=False
        )

    def embeddings(self, texts, *, query):
        prefix = "query: " if query else "passage: "
        vectors = []
        for i in range(0, len(texts), 16):
            tokens = self.tokenizer(
                [prefix + t for t in texts[i : i + 16]],
                max_length=512,
                padding=True,
                truncation=True,
                return_tensors="pt",
            )
            with self.torch.inference_mode():
                hidden = self.model(**tokens).last_hidden_state
                mask = tokens.attention_mask.unsqueeze(-1)
                means = (hidden * mask).sum(dim=1) / mask.sum(dim=1)
                vectors.extend(
                    self.torch.nn.functional.normalize(means, p=2, dim=1).tolist()
                )
        return vectors


def rank(items, queries, encoder, cache=None):
    """Rank passages by their best cosine similarity across active subqueries."""
    require(
        items and len({row["id"] for row in items}) == len(items),
        "empty or duplicate passage catalog",
    )
    cache = {} if cache is None else cache
    keys = [key for key in TYPES if queries.get(key)] or ["all"]
    ranked = []
    for key in keys:
        vector_key = ("passage", digest([row["text"] for row in items]))
        if vector_key not in cache:
            cache[vector_key] = encoder.embeddings(
                [row["text"] for row in items], query=False
            )
        query_key = ("query", queries[key])
        if query_key not in cache:
            (cache[query_key],) = encoder.embeddings([queries[key]], query=True)
        query = cache[query_key]
        vectors = cache[vector_key]
        scores = [
            (float(sum(a * b for a, b in zip(query, vector, strict=True))), row)
            for vector, row in zip(vectors, items, strict=True)
        ]
        require(all(math.isfinite(score) for score, _ in scores), "nonfinite cosine")
        raw = sorted(scores, key=lambda x: (-x[0], x[1]["id"]))[:40]
        ranked.extend(raw)
    unique = {}
    for score, row in sorted(ranked, key=lambda x: (-x[0], x[1]["id"])):
        unique.setdefault(row["id"], dict(row, retrieval_score=score))
    return list(unique.values())[:8]
