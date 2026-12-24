"""Export the shortened encoder and the two trained heads to ONNX: the files the player runs.

Needs the official checkpoint (or encoder.safetensors) in models/m2bert/, PyTorch,
Transformers and onnx.

  python tools/export_onnx.py [--encoder] [--heads]
Writes models/m2bert/encoder.onnx (its weights in 4 bits, about 21 MB); with --heads
voice_edges.onnx and voice_roles.onnx (after training them). Then compares ONNX Runtime,
as the player runs it, with PyTorch on random inputs of several lengths and fails if the
outputs differ by more than float rounding.
"""
import argparse
import os
from pathlib import Path
import sys
import tempfile

import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from guitar_player.music_model import MODEL_DIR, onnx_session, vocabulary  # noqa: E402
from guitar_player.roles import GEOMETRY  # noqa: E402
from tools.m2bert import EDGE_GEOMETRY, EdgeHead, RoleHead, load_head, rounded, shortened  # noqa: E402

OPSET = 17


def random_ids(length, rng):
    vocab = vocabulary()
    return np.stack([rng.integers(0, len(vocab[k]), length) for k in ('Bar', 'Position', 'Pitch', 'Duration')], axis=-1)[None].astype(np.int64)


def write(target, save):
    """A new file, put in place when it is complete."""
    with tempfile.TemporaryDirectory(dir=target.parent) as folder:
        save(Path(folder)/target.name)
        os.replace(Path(folder)/target.name, target)
    print(f'{target.name}: {target.stat().st_size/1e6:.1f} MB')


def four_bit(name, values):
    """An ONNX tensor of whole numbers from -8 to 7, two in a byte."""
    flat = (values.reshape(-1).astype(np.int8) & 15).astype(np.uint8)
    flat = np.append(flat, np.zeros(len(flat) % 2, np.uint8))
    return TensorProto(name=name, data_type=TensorProto.INT4, dims=values.shape, raw_data=(flat[::2] | flat[1::2] << 4).tobytes())


def compact(model):
    """Every large weight matrix as 4-bit whole numbers and one scale per output (m2bert.rounded),
    turned back into floats when the model is loaded."""
    used = {x for node in model.graph.node if node.op_type == 'MatMul' for x in node.input}
    kept, stored, nodes = [], [], []
    for tensor in model.graph.initializer:
        if tensor.name not in used or len(tensor.dims) != 2:
            kept.append(tensor)
            continue
        whole, scale = rounded(numpy_helper.to_array(tensor).T)
        names = [f'{tensor.name}_{part}' for part in ('whole', 'scale', 'zero')]
        stored += [four_bit(names[0], whole.T), numpy_helper.from_array(scale, names[1]), four_bit(names[2], np.zeros(len(scale), np.int8))]
        nodes.append(helper.make_node('DequantizeLinear', names, [tensor.name], domain='com.microsoft', axis=1))
    others = list(model.graph.node)
    del model.graph.initializer[:], model.graph.node[:]
    model.graph.initializer.extend(kept+stored)
    model.graph.node.extend(nodes+others)
    model.opset_import.append(helper.make_opsetid('com.microsoft', 1))
    model.ir_version = max(10, model.ir_version)           # the first with 4-bit numbers
    return model


def export_encoder(folder=MODEL_DIR):
    ids = torch.from_numpy(random_ids(300, np.random.default_rng(0)))

    def save(path):
        with torch.inference_mode():
            torch.onnx.export(shortened(round_weights=False), (ids,), str(path), input_names=['ids'], output_names=['features'],
                              dynamic_axes={'ids': {1: 'notes'}, 'features': {1: 'notes'}}, opset_version=OPSET, dynamo=False)
        onnx.save(compact(onnx.load(path)), path)
    write(folder/'encoder.onnx', save)


def export_heads(folder=MODEL_DIR):
    n = 50
    edges, roles = load_head(EdgeHead(), 'voice_edges', folder), load_head(RoleHead(), 'voice_roles', folder)
    with torch.inference_mode():
        write(folder/'voice_edges.onnx', lambda path: torch.onnx.export(
            edges, (torch.randn(n, 768), torch.randn(n, 768), torch.randn(n, EDGE_GEOMETRY)), str(path),
            input_names=['left', 'right', 'geometry'], output_names=['logits'],
            dynamic_axes={k: {0: 'pairs'} for k in ('left', 'right', 'geometry', 'logits')}, opset_version=OPSET, dynamo=False))
        write(folder/'voice_roles.onnx', lambda path: torch.onnx.export(
            roles, (torch.randn(1, n, 768), torch.randn(1, n, GEOMETRY)), str(path),
            input_names=['features', 'geometry'], output_names=['logits'],
            dynamic_axes={k: {1: 'notes'} for k in ('features', 'geometry', 'logits')}, opset_version=OPSET, dynamo=False))


def differences(encoder=True, heads=True, folder=MODEL_DIR):
    """{input: the largest difference between ONNX Runtime and PyTorch}."""
    rng, worst = np.random.default_rng(1), {}

    def compare(name, network, inputs):
        with torch.inference_mode():
            expected = network(*map(torch.from_numpy, inputs.values())).numpy()
        worst[name] = float(np.abs(sessions[network].run(None, inputs)[0]-expected).max())

    def normal(*shape):
        return rng.normal(size=shape).astype(np.float32)
    sessions = {}
    if encoder:
        network = shortened()
        sessions[network] = onnx_session(folder/'encoder.onnx')
        for length in (1, 57, 300, 1024):
            compare(f'encoder {length}', network, {'ids': random_ids(length, rng)})
    if heads:
        edges, roles = load_head(EdgeHead(), 'voice_edges', folder), load_head(RoleHead(), 'voice_roles', folder)
        sessions[edges], sessions[roles] = onnx_session(folder/'voice_edges.onnx'), onnx_session(folder/'voice_roles.onnx')
        for n in (1, 4096):
            compare(f'edges {n}', edges, {'left': normal(n, 768), 'right': normal(n, 768), 'geometry': normal(n, EDGE_GEOMETRY)})
        for n in (1, 2000):
            compare(f'roles {n}', roles, {'features': normal(1, n, 768), 'geometry': normal(1, n, GEOMETRY)})
    return worst


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--encoder', action='store_true')
    parser.add_argument('--heads', action='store_true')
    args = parser.parse_args()
    if args.encoder:
        export_encoder()
    if args.heads:
        export_heads()
    worst = differences(args.encoder, args.heads)
    for name, value in worst.items():
        print(f'{name:14} max |ONNX - PyTorch| = {value:.2e}')
    if max(worst.values(), default=0.) > 1e-3:
        raise SystemExit('ONNX outputs differ from PyTorch')


if __name__ == '__main__':
    main()
