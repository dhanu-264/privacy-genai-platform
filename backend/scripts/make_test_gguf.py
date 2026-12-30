"""Write a tiny RANDOM-WEIGHT llama model to smoke-test llama.cpp integration. Output is gibberish."""
import sys

import numpy as np
from gguf import GGUFWriter, TokenType

out = sys.argv[1]
special = ["<unk>", "<s>", "</s>"]
tokens = special + [f"<0x{b:02X}>" for b in range(256)] + list("▁abcdefghijklmnopqrstuvwxyz.,")
types = [TokenType.UNKNOWN, TokenType.CONTROL, TokenType.CONTROL] + [TokenType.BYTE] * 256 \
    + [TokenType.NORMAL] * (len(tokens) - 259)
V, E, H, L = len(tokens), 32, 4, 1
rng = np.random.default_rng(7)
w = GGUFWriter(out, "llama")
w.add_context_length(4096); w.add_embedding_length(E); w.add_block_count(L)
w.add_feed_forward_length(64); w.add_head_count(H); w.add_head_count_kv(H)
w.add_layer_norm_rms_eps(1e-5); w.add_rope_dimension_count(E // H)
w.add_tokenizer_model("llama"); w.add_token_list([t.encode() for t in tokens])
w.add_token_scores([0.0] * V); w.add_token_types(types)
w.add_bos_token_id(1); w.add_eos_token_id(2); w.add_unk_token_id(0)
w.add_chat_template("{% for m in messages %}{{ m['role'] }}: {{ m['content'] }}\n{% endfor %}assistant: ")


def t(name, *shape):
    w.add_tensor(name, (rng.standard_normal(shape) * 0.02).astype(np.float32))


t("token_embd.weight", V, E); t("output.weight", V, E)
w.add_tensor("output_norm.weight", np.ones(E, np.float32))
for i in range(L):
    for n in ("attn_norm", "ffn_norm"):
        w.add_tensor(f"blk.{i}.{n}.weight", np.ones(E, np.float32))
    for n in ("attn_q", "attn_k", "attn_v", "attn_output"):
        t(f"blk.{i}.{n}.weight", E, E)
    t(f"blk.{i}.ffn_gate.weight", 64, E); t(f"blk.{i}.ffn_up.weight", 64, E); t(f"blk.{i}.ffn_down.weight", E, 64)
w.write_header_to_file(); w.write_kv_data_to_file(); w.write_tensors_to_file(); w.close()
