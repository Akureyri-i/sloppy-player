"""The PyTorch side of the models, for exporting and training only (the player needs none of it):
M2BERT with its official weights, the shortened encoder the player runs, and the two small
networks trained on what it gives for every note.

The shortened encoder is the first LAYERS of M2BERT's 12 layers: the small networks do as well
on their output as on the last layer's (see MODEL_CARD.md). Its weights are rounded to 4 bits,
whole numbers from -7 to 7 times one scale per output.
"""
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from guitar_player.music_model import MODEL_DIR, encode_notes, extract, vocabulary  # noqa: E402
from guitar_player.roles import GEOMETRY, ROLES  # noqa: E402

CHECKPOINT_SHA256 = 'cf15015f8ed1bdf94983812ffb3229e51548b676dc5ceda76b91a09056b40f63'      # model_best.ckpt
# encoder.safetensors: the checkpoint's state_dict alone (tools/export_encoder_weights.py), same features.
WEIGHTS_SHA256 = '63b563f8f3eafed8c9819eb2a93b3753da092275d33f0125a715a0a9c20127ca'
LAYERS = 8
LEVELS = 7
ENCODER = f'the first {LAYERS} of 12 layers, 4-bit weights'
EDGE_GEOMETRY = 16


class AttributeEmbedding(nn.Module):
    def __init__(self, count):
        super().__init__()
        self.lut = nn.Embedding(count, 256)

    def forward(self, x):
        return self.lut(x)*16.


class MusicEncoder(nn.Module):
    """The published four-attribute embedding and ModernBERT. The names match the official
    checkpoint, so its weights load with strict checks."""
    def __init__(self, config, vocab):
        from transformers import AutoModel
        super().__init__()
        self.note_bert1 = AutoModel.from_config(config, attn_implementation='sdpa')
        self.word_emb = nn.ModuleList([AttributeEmbedding(len(vocab[k])) for k in ('Bar', 'Position', 'Pitch', 'Duration')])
        self.in_linear = nn.Linear(1024, 768)

    def forward(self, ids):
        x = self.in_linear(torch.cat([layer(ids[..., i]) for i, layer in enumerate(self.word_emb)], dim=-1))
        return self.note_bert1(inputs_embeds=x, attention_mask=torch.ones(ids.shape[:2], device=ids.device),
                               output_hidden_states=False).last_hidden_state


def official(directory=MODEL_DIR):
    """M2BERT as published, all 12 layers, on the CPU."""
    from transformers import ModernBertConfig
    path, expected = Path(directory)/'encoder.safetensors', WEIGHTS_SHA256
    if not path.is_file():
        path, expected = Path(directory)/'model_best.ckpt', CHECKPOINT_SHA256
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != expected:
            raise SystemExit(f'{path.name} is not the expected file')
    config = ModernBertConfig(**json.loads((MODEL_DIR/'config.json').read_text()))
    config.vocab_size, config.num_hidden_layers, config.max_position_embeddings, config.pad_token_id = 10, 12, 1024, -1
    config.attention_dropout = config.mlp_dropout = .1
    config.reference_compile = False
    network = MusicEncoder(config, vocabulary())
    if path.suffix == '.safetensors':
        from safetensors.torch import load_file
        state = load_file(str(path))
    else:
        state = torch.load(path, map_location='cpu', weights_only=True)['state_dict']       # refuses arbitrary code in the file
    network.load_state_dict(state, strict=True)
    return network.eval()


def rounded(weight):
    """A weight matrix [outputs, inputs] as whole numbers and one scale per output, the scale
    with the least squared error."""
    peak = np.abs(weight).max(1, keepdims=True)
    tries = []
    for part in (1., .9, .8, .7, .6, .5, .4):
        scale = np.maximum(peak*np.float32(part)/np.float32(LEVELS), np.float32(1e-9))
        whole = np.clip(np.round(weight/scale), -LEVELS, LEVELS)
        tries.append((((whole*scale-weight)**2).sum(1), whole, scale))
    best = np.argmin([error for error, _, _ in tries], axis=0)
    rows = np.arange(len(best))
    return (np.stack([whole for _, whole, _ in tries])[best, rows].astype(np.int8),
            np.stack([scale for _, _, scale in tries])[best, rows, 0])


def shortened(directory=MODEL_DIR, round_weights=True):
    """The encoder the player runs; without rounding, as it is exported before its weights are stored in 4 bits."""
    network = official(directory)
    network.note_bert1.layers = network.note_bert1.layers[:LAYERS]
    network.note_bert1.final_norm = nn.Identity()
    if round_weights:
        with torch.no_grad():
            for module in network.modules():
                if isinstance(module, nn.Linear):
                    whole, scale = rounded(module.weight.numpy())
                    module.weight.copy_(torch.from_numpy(whole*scale[:, None]))
    return network


class Encoder:
    """The shortened encoder in PyTorch, with the features of every note as the player computes them."""
    def __init__(self, device=None):
        self.device = device or ('cuda' if torch.cuda.is_available() else 'cpu')
        self.network = shortened().to(self.device)

    def run(self, ids):
        with torch.inference_mode():
            return self.network(torch.as_tensor(ids, device=self.device))[0].float().cpu().numpy()

    def features(self, song, notes):
        """(encoded notes, [notes, 768] features in their order)."""
        encoded = encode_notes(song, notes)
        return encoded, extract(self.run, encoded)


class EdgeHead(nn.Module):
    """Whether one note continues the voice of another (guitar_player/voice_edges.py)."""
    def __init__(self, use_model=True):
        super().__init__()
        self.use_model = use_model
        if use_model:
            self.projection = nn.Linear(768, 32, bias=False)
        self.classifier = nn.Sequential(nn.Linear(144 if use_model else EDGE_GEOMETRY, 64), nn.GELU(),
                                        nn.Linear(64, 32), nn.GELU(), nn.Linear(32, 1))

    def forward(self, left, right, geometry):
        if self.use_model:
            a = self.projection(F.layer_norm(left, (768,)))
            b = self.projection(F.layer_norm(right, (768,)))
            geometry = torch.cat([a, b, torch.abs(a-b), a*b, geometry], dim=-1)
        return self.classifier(geometry).squeeze(-1)


class RoleHead(nn.Module):
    """Melody, second melody or accompaniment (guitar_player/roles.py): projected features and
    geometry, then a bidirectional GRU over the song's notes in onset order (melody is a
    property of the line)."""
    def __init__(self, use_model=True):
        super().__init__()
        self.use_model = use_model
        if use_model:
            self.projection = nn.Linear(768, 64, bias=False)
        self.inner = nn.Sequential(nn.Linear((64 if use_model else 0)+GEOMETRY, 64), nn.GELU())
        self.sequence = nn.GRU(64, 64, batch_first=True, bidirectional=True)
        self.out = nn.Sequential(nn.Linear(192, 64), nn.GELU(), nn.Linear(64, len(ROLES)))

    def forward(self, features, geometry):          # [batch, notes, ...]
        if self.use_model:
            geometry = torch.cat([self.projection(F.layer_norm(features, (768,))), geometry], dim=-1)
        x = self.inner(geometry)
        s, _ = self.sequence(x)
        return self.out(torch.cat([s, x], dim=-1))


def load_head(head, name, directory=MODEL_DIR):
    """A trained head, from <name>.safetensors."""
    from safetensors.torch import load_file
    head.load_state_dict(load_file(Path(directory)/f'{name}.safetensors'), strict=True)
    return head.eval()
