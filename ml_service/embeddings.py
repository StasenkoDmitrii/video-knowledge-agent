from functools import cache

from .device import _device_options


@cache
def _embedding_model():
    from transformers import AutoModel, AutoTokenizer

    model_id = "intfloat/multilingual-e5-base"
    tokenizer = AutoTokenizer.from_pretrained(model_id)
    options = _device_options()
    device = "cuda:0" if options["device"] == 0 else "cpu"
    model = AutoModel.from_pretrained(model_id, dtype=options["dtype"]).to(device).eval()
    return tokenizer, model


def ml_embed_texts(texts: list[str], *, is_query: bool = False) -> list[list[float]]:
    import torch

    tokenizer, model = _embedding_model()
    prefix = "query: " if is_query else "passage: "
    embeddings = []
    with torch.inference_mode():
        for start in range(0, len(texts), 16):
            batch = tokenizer(
                [prefix + text for text in texts[start:start + 16]],
                padding=True, truncation=True, max_length=512, return_tensors="pt",
            ).to(model.device)
            hidden = model(**batch).last_hidden_state.float()
            mask = batch["attention_mask"].unsqueeze(-1).bool()
            pooled = hidden.masked_fill(~mask, 0).sum(dim=1) / mask.sum(dim=1)
            embeddings.extend(torch.nn.functional.normalize(pooled, dim=1).cpu().tolist())
    return embeddings
