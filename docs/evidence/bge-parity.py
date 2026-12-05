import sys, numpy as np, torch
from pathlib import Path
sys.path.insert(0, "backend")
from app.indexer.embedder import Embedder, default_model_dir, lock_entry, QUERY_PREFIX
from transformers import AutoTokenizer, BertModel
d = Path("models/cache") / "BAAI__bge-small-en-v1.5" / lock_entry()["commit"]
mine = Embedder(d)
tok = AutoTokenizer.from_pretrained(d, local_files_only=True)
ref = BertModel.from_pretrained(d, local_files_only=True, use_safetensors=True).eval()
texts = [
  "CSCE-4502 AI Security (3 credits). Prerequisites: CSCE-3401 (Introduction to Computer Security).",
  "External course SEC 201, 3 credit hours. Topics: Hash functions and MACs; Threat modeling.",
  "Can I register for AI Security next term?",
  "Café naïve résumé — Ünïcödé, “quotes”, emoji 🙂, 中文字符, tabs\tand\nnewlines!!",
  "a" * 300 + " supercalifragilisticexpialidocious " + "word " * 600,   # > 512 tokens: truncation
  "",
]
worst_tok, worst = 0, 0.0
for query in (False, True):
    batch = [(QUERY_PREFIX if query else "") + t for t in texts]
    enc = tok(batch, padding=True, truncation=True, max_length=512, return_tensors="pt")
    for i, t in enumerate(batch):
        a = mine.tok.encode(t); b = [x for x in enc["input_ids"][i].tolist() if x != 0]
        worst_tok += a != b
    with torch.no_grad():
        cls = ref(**enc).last_hidden_state[:, 0]
    r = torch.nn.functional.normalize(cls, dim=-1).numpy()
    m = mine.embed(texts, query=query)
    worst = max(worst, float(np.abs(m - r).max()))
    print("query" if query else "doc  ", "cosine(mine, ref) per text:", np.round((m * r).sum(1), 7).tolist())
print("token-id mismatches:", worst_tok)
print("max abs difference in any embedding value:", f"{worst:.2e}")
q = mine.embed(["Which course covers threat modeling and hash functions?"], query=True)
docs = mine.embed(["SEC 201 covers hash functions, MACs and threat modeling.", "Calculus I: limits, derivatives and integrals.", "Shakespeare's sonnets and poetry."])
print("sanity: similarity of a security question to [security, calculus, poetry] docs:", np.round(docs @ q[0], 3).tolist())
print("reference versions: torch", torch.__version__, "| transformers", __import__("transformers").__version__)
