"""Get M2BERT's official files, to export the encoder again or to train the heads. The player
needs none of this: the models it runs are in models/m2bert/.

  python tools/setup_model.py [--install]
Downloads the official checkpoint (749 MB), its vocabulary and configuration into
models/m2bert/, each checked against its SHA-256; no downloaded code is run. --install first
installs PyTorch (CPU) and the packages of requirements-export.txt.
"""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import urllib.request

ROOT=Path(__file__).resolve().parents[1]
FILES={
 'model_best.ckpt':('https://media.githubusercontent.com/media/york135/M2BERT_files/main/M2BERT_pretrained_model/model_best.ckpt',
                    'cf15015f8ed1bdf94983812ffb3229e51548b676dc5ceda76b91a09056b40f63'),
 'CP.pkl':('https://raw.githubusercontent.com/york135/M2BERT/main/data_creation/prepare_data/dict/CP.pkl',
           'a84a4aeb14201af952acffa46d7dd04f8780a398d76af043f2f057a5c431885d'),
 'config.json':('https://huggingface.co/answerdotai/ModernBERT-base/resolve/main/config.json',
                '1609d59e627c33eaed524b4f01e546d42e84190a079a5a5ded84b212c41c324f')}


def sha(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()


def download(url,target,expected):
    """Only replace a file after the complete download passes its checksum."""
    target=Path(target);target.parent.mkdir(parents=True,exist_ok=True)
    temporary=None
    try:
        digest=hashlib.sha256();size=0;last=0
        with urllib.request.urlopen(url,timeout=90) as source, tempfile.NamedTemporaryFile(
                'wb',dir=target.parent,delete=False,suffix='.part') as output:
            temporary=Path(output.name)
            while block:=source.read(1024*1024):
                output.write(block);digest.update(block);size+=len(block)
                if size-last>=16*1024*1024:
                    print(f'  {size//(1024*1024)} MiB',flush=True);last=size
        if digest.hexdigest()!=expected:raise ValueError('Checksum mismatch: '+target.name)
        os.replace(temporary,target)
    finally:
        if temporary:temporary.unlink(missing_ok=True)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--install',action='store_true')
    args=parser.parse_args();folder=ROOT/'models'/'m2bert'
    if args.install:
        subprocess.run([sys.executable,'-m','pip','install','torch==2.8.0','--index-url','https://download.pytorch.org/whl/cpu'],check=True)
        subprocess.run([sys.executable,'-m','pip','install','-r',str(ROOT/'requirements-export.txt')],check=True)
    for name,(url,expected) in FILES.items():
        target=folder/name
        if target.exists() and sha(target)==expected:continue
        print('Downloading',name,flush=True)
        download(url,target,expected)
    print('The official files are in',folder)


if __name__=='__main__':main()
